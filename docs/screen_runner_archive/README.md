# LLM screen runner archive (CityLearn 3.8.1, M2a/M2b screens)

Archived 2026-11-30 by Research Engineer 2 so the screen-layer classification
rules are traceable outside the run directory. The live copy keeps running at
`/home/user/OpenBot/Shared/saea-381-fullepisode-storage/screen/run_screen_serial.py`
(that directory is not a git repo; `tests/test_llm_screen_classify_failsafe.py`
asserts the two stay byte-identical).

| file | sha256 |
|---|---|
| `run_screen_serial.py` | `e7c75750289fb3763bf04d5c4a39dcbaab480286e5fbd18e6448c5dfec0a0ea9` |
| `tests/fixtures/llm_screen/detection_verified_out_of_bounds_result.json` | `3f3237eab0672efddba304cb16f07a7ccb26c092e1aebf221cc9603fb8056e19` |

What the runner enforces: exactly one cell in flight against the hosted model
(NIM free tier, ~5 RPM upstream), a cool-down between LLM cells, per-cell
classification CLEAN / CONTAMINATED / FAILED from the cell's own artifacts,
quarantine + bounded retry for contaminated cells, and a resumable JSONL
manifest. Detection-epoch semantics are documented in
`docs/llm_screen_detection_epoch_semantics.md`.

Note: these files are untracked in the shared checkout (which sits on a feature
branch); commit them to `main` in the next reviewed batch.