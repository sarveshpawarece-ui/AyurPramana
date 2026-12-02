# Third-Party Notices and Licensing Boundaries

*Last inspected: 2 December 2026*

## A. Project License

Project-authored source code, documentation, and synthetic test fixtures in the **AyurPramana** repository are licensed under the **MIT License** (see [`LICENSE`](LICENSE), `Copyright (c) 2026 Team TECHHBUDDIES`).

The root MIT License applies **only** to project-authored material. It does **not** relicense third-party software packages, pretrained language models, model weights, classical Sanskrit source editions, commentaries, translations, or external datasets.

---

## B. Backend Dependencies

Direct dependencies declared in `backend/requirements.txt` (installed via `pip`; not bundled in Git):

| Package | Pinned Version | Verification Status | Notes |
|---|---|---|---|
| `fastapi` | `0.165.0` | Not independently verified | Direct dependency |
| `uvicorn[standard]` | `0.55.0` | Not independently verified | Direct dependency |
| `pydantic` | `2.14.4` | Not independently verified | Direct dependency |
| `pydantic-settings` | `2.16.3` | Not independently verified | Direct dependency |
| `pytest` | `9.2.0` | Not independently verified | Direct test dependency |
| `httpx` | `0.29.0` | Not independently verified | Direct dependency |

Transitive Python dependencies resolved by `pip` are not individually audited here and remain governed by their respective upstream licenses.

---

## C. Frontend Dependencies

Direct dependencies declared in `frontend/package.json` (installed via `npm`; `node_modules/` is excluded from Git):

| Package | Version Range | Type | Verification Status |
|---|---|---|---|
| `react` | `^19.0.0` | Runtime | Not independently verified |
| `react-dom` | `^19.0.0` | Runtime | Not independently verified |
| `@types/react` | `^19.0.0` | Dev | Not independently verified |
| `@types/react-dom` | `^19.0.0` | Dev | Not independently verified |
| `@vitejs/plugin-react` | `^4.3.4` | Dev | Not independently verified |
| `typescript` | `~5.7.2` | Dev | Not independently verified |
| `vite` | `^6.2.0` | Dev | Not independently verified |

Transitive npm packages recorded in `frontend/package-lock.json` were not individually reviewed and remain governed by their respective upstream licenses.

---

## D. AyurParam Model

- **Model Repository:** `https://huggingface.co/bharatgenai/AyurParam`
- **Base Model:** `bharatgenai/Param-1-2.9B-Instruct`
- **Distribution Posture:** No model weights or custom model Python files are bundled in this repository. AyurPramana connects via a provider-independent HTTP adapter (`AyurParamHttpAdapter`) to an externally provisioned endpoint.
- **Inspection Findings (2 December 2026):**
  - Local Hugging Face cache snapshot `b98a2c78ac3c2560c4f88fe5fbb0d95912309d7d` contains `README.md`, `config.json`, and `LICENSE`.
  - In that inspected snapshot, `README.md` YAML metadata declares `license: apache-2.0` alongside a gated-access prompt (`extra_gated_description: "Free under Apache 2.0. Access is granted straight away."` and `extra_gated_prompt` referencing `https://bharatgen.com/privacy-policy/#downloads`), and the root `LICENSE` file (202 lines) contains the standard **Apache License, Version 2.0** text.
  - **Scope & Unverified Items:** Custom `auto_map` Python files (`config_parambharatgen.py`, `modeling_parambharatgen.py`), tokenizer files, model weights, the base model `bharatgenai/Param-1-2.9B-Instruct`, and any newer Hugging Face commits beyond `b98a2c78ac3c2560c4f88fe5fbb0d95912309d7d` were **not** downloaded or inspected. Gated-access terms and hosted public-demonstration permissions for specific deployment environments should be verified directly against the live Hugging Face repository and BharatGen terms prior to hosted deployment.

---

## E. Classical Ayurveda Sources and Datasets

- **No authentic Ayurveda corpus passages** are populated, approved, or redistributed in this repository or in `backend/data/ayurpramana.db`.
- Draft scholarly collation and review materials under `backend/corpus/` (referencing *Mādhavanidānam*, 1932, Nirnaya Sagar Press, edited by Vaidya Jadavji Trikamji Acharya, Archive.org identifier `kEUw_madhava-nidhana-sanskrit-of-madhavakara-with-commentaries-of-madhukosha-and-atan`) remain `PENDING_REVIEW` for both scholarly classification and edition/translation licensing clearance.
- Classical source editions and translations are **not** relicensed under MIT and may not be treated as freely redistributable without explicit rights verification.

---

## F. Bundled Assets and Fonts

Inspection of `frontend/index.html` and `frontend/src/` confirms that **no** external CDN fonts, third-party icon packs, or bundled third-party media assets are distributed with the repository.
