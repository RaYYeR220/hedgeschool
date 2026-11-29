// Which GGUF the in-browser page loads for each run. A graduate is the student with its adapter merged
// and quantised (scripts/export_graduate.py), uploaded to the run's Hugging Face repo.

export type GraduateModel = {
  /** Direct download URL of a single-file GGUF (Hugging Face resolve URLs work). */
  ggufUrl: string;
  /** What the page calls the model it is running. */
  title: string;
  /** true while the run's own graduate has not been uploaded and the page runs the untaught student. */
  isBase: boolean;
  /** Download size, shown before the visitor starts the download. */
  sizeMB?: number;
};


export const GRADUATES: Record<string, GraduateModel> = {
  "20261129-161933-43f2": {
    ggufUrl: "https://huggingface.co/Rayyer220/hedgeschool-gpu-shopper/resolve/main/graduate-Q4_K_M.gguf",
    title: "Hedgeschool graduate: Vast GPU shopper (Qwen3.5-0.8B, Q4_K_M)",
    isBase: false,
    sizeMB: 535,
  },
  "20261129-170913-6019": {
    ggufUrl: "https://huggingface.co/Rayyer220/hedgeschool-dates/resolve/main/graduate-Q4_K_M.gguf",
    title: "Hedgeschool graduate: casual dates (Qwen3.5-0.8B, Q4_K_M)",
    isBase: false,
    sizeMB: 535,
  },
};

export const graduateFor = (runId: string): GraduateModel | null => GRADUATES[runId] ?? null;
