# Review Hedgeschool in five minutes

1. **Open the site:** https://hedgeschool.vercel.app. The globe is drawn from a snapshot of real Vast offers; hover a cross for its row.
2. **Watch a lesson:** https://hedgeschool.vercel.app/lessons/20261129-161933-43f2. Before anything plays, your browser recomputes the whole hash chain (badge at the top right). Scrub the timeline:
   - the Dean's syllabus;
   - the two independently written graders agreeing;
   - the sealed exam and its controls;
   - the Bursar's market search;
   - the sign-off cards (one benchmark request denied by the person, one rental approved);
   - training on an interruptible RTX 3090 rented on Vast;
   - the exam board and the receipt.
3. **See a lesson move:** https://hedgeschool.vercel.app/lessons/20261129-170913-6019. Halfway through, the owner pulled the machine (`drill.evict`). The watchdog saw it stop, the Bursar rented a second RTX 3090, and the lesson continued from its last checkpoint on the Hugging Face Hub.
4. **Try to break a log:** https://hedgeschool.vercel.app/verify. Load a run and press "Tamper with one event"; the page shows the exact link that breaks.
5. **Ask a graduate yourself:** https://hedgeschool.vercel.app/graduate/20261129-161933-43f2. The model downloads once (about half a gigabyte) and answers in your browser on WebGPU, with a CPU fallback. The weights are public at https://huggingface.co/Rayyer220/hedgeschool-gpu-shopper.
6. **Check the claims against the code:** [CLAIMS.md](CLAIMS.md) maps every number to the file, event or command that backs it, and lists what we do not claim.

## Run it yourself

```bash
uv sync && uv run pytest -q                                    # the school's own test suite
uv run hedgeschool market --interruptible                      # the live Vast market, no key needed
uv run hedgeschool verify web/public/runs/20261129-161933-43f2/log.jsonl
```

A full lesson needs a Vast API key, a Hugging Face write token and an OpenAI-compatible endpoint for the faculty (`scripts/brains_on_vast.py up` serves one from your own Vast GPU); see the README.
