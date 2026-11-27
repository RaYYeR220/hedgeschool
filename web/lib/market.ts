// Reads the Vast offer snapshot (public/data/offers.json) and folds it into what the hero globe draws:
// one cross per geolocation with its offer count, host count and cheapest per-GPU price.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { GEO, HERO_ROUTE } from "./globe-data";

type Offer = {
  id: number;
  gpu_name: string;
  num_gpus: number;
  dph_total: number;
  min_bid: number | null;
  dlperf: number;
  geolocation: string | null;
  host_id: number;
  type: string;
};

/** [geolocation, lat, lon, offers, hosts, cheapest GPU name, cheapest $/h per GPU] */
export type Loc = [string, number, number, number, number, string, number];

export type HeroOffer = { id: number; gpu: string; bid: number; dlperf: number; where: string };

export type MarketView = {
  fetched: string;
  offers: number;
  hosts: number;
  countries: number;
  locs: Loc[];
  route: { kr: HeroOffer | null; ab: HeroOffer | null; fr: HeroOffer | null };
};

const shortGpu = (g: string) => g.replace(/ (SXM4?|WS|PCIE)$/i, "");

function load(): { fetched: string; offers: Offer[] } {
  try {
    const raw = JSON.parse(readFileSync(join(process.cwd(), "public", "data", "offers.json"), "utf-8"));
    return { fetched: String(raw.fetched ?? ""), offers: Array.isArray(raw.offers) ? raw.offers : [] };
  } catch {
    return { fetched: "", offers: [] };
  }
}

export function marketView(): MarketView {
  const { fetched, offers } = load();
  // the snapshot lists some offers twice (once on-demand, once as a bid); count each offer id once
  const unique = new Map<number, Offer>();
  for (const o of offers) if (!unique.has(o.id)) unique.set(o.id, o);
  const by = new Map<string, { ids: Set<number>; hosts: Set<number>; cheap: number; gpu: string }>();
  for (const o of offers) {
    const g = o.geolocation;
    if (!g) continue;
    const r = by.get(g) ?? { ids: new Set(), hosts: new Set(), cheap: Infinity, gpu: "" };
    r.ids.add(o.id);
    r.hosts.add(o.host_id);
    const unit = o.dph_total / Math.max(1, o.num_gpus);
    if (unit < r.cheap) {
      r.cheap = unit;
      r.gpu = shortGpu(o.gpu_name);
    }
    by.set(g, r);
  }
  const locs: Loc[] = [];
  for (const [g, r] of by) {
    const at = GEO[g];
    if (!at) continue; // a geolocation the globe has no coordinates for is left off the map, not guessed
    locs.push([g, at[0], at[1], r.ids.size, r.hosts.size, r.gpu, Math.round(r.cheap * 1000) / 1000]);
  }
  locs.sort((a, b) => b[3] - a[3]);
  const countries = new Set([...unique.values()].map((o) => (o.geolocation ?? "").split(", ").pop()).filter(Boolean));
  const pick = (id: number): HeroOffer | null => {
    const rows = offers.filter((o) => o.id === id);
    const o = rows.find((x) => x.type === "bid") ?? rows[0];
    if (!o) return null;
    return { id, gpu: shortGpu(o.gpu_name), bid: o.min_bid ?? o.dph_total, dlperf: Math.round(o.dlperf), where: o.geolocation ?? "" };
  };
  return {
    fetched,
    offers: unique.size,
    hosts: new Set([...unique.values()].map((o) => o.host_id)).size,
    countries: countries.size,
    locs,
    route: { kr: pick(HERO_ROUTE.kr.id), ab: pick(HERO_ROUTE.ab.id), fr: pick(HERO_ROUTE.fr.id) },
  };
}
