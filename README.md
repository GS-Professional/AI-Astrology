# AI-Astrology

AI-Astrology is a personal Vedic astrology workspace. Open the checkout in a shell-capable AI agent and ask it to follow [AGENTS.md](AGENTS.md). Give it your date of birth, local birth time, city/region, and your question. The agent uses the local chart engine and your locally installed classical notes.

## Install

Use Python 3.11–3.13, Git, a writable folder, and access to PyPI and GitHub. Python 3.11 is recommended where a Swiss Ephemeris wheel is available. On a platform without a wheel for the pinned binding, setup needs a C/C++ compiler and Python development headers.

Before running setup, copy the nine book notes from `Jyotish_AI/references/` in your original workspace archive to the checkout’s `references/` folder. Keep the filenames and file contents unchanged so the existing passage IDs and hashes still match. The checkout includes [the source manifest](references/corpus_metadata.json) with the exact filenames and hashes. Setup’s reading checks and the full consultation workflow depend on these local files.

```bash
python setup.py
python astro.py status
```

Use `python3` if that is your interpreter name. The same Python commands work on Windows, macOS, and Linux when their prerequisites are available. On POSIX shells, `./astro` is shorthand for `python astro.py`. Setup creates `.venv`, installs the pinned PyJHora revision and matching ephemeris files, builds the local book index, and checks sample calculations. If the environment is damaged, use `python setup.py --repair`.

The agent needs a terminal and access to read and write the workspace across sessions. Use the same folder or set `JYOTISH_WORKSPACE` to an existing durable location. Each person's files are isolated under `workspace/charts/ID/`. Chart calculation, book lookup, and follow-ups use local data. Place-name lookup uses Nominatim and sends only the place name. Supplying coordinates and a historical timezone or offset works without geocoding.

## Daily workflow

| Command after `python astro.py` | Result |
|---|---|
| `context [--chart ID]` | Loads the always-read memory digest and pending questions |
| `birth --help` | Shows arguments for resolving birth details before computing |
| `create --help` | Shows arguments for computing or reusing a full natal chart |
| `charts` / `activate --chart ID` | Lists charts or selects one for follow-ups |
| `study --question "…"` | Creates a classical study packet and method draft before chart evidence |
| `source --query Q0001 REF_ID` | Opens the full passage and registers it for the method |
| `prepare --query Q0001` | Checks the completed method, then builds dated evidence and synthesis drafts |
| `extract --query Q0001 PATH` | Reads an exact path from the query evidence |
| `include --query Q0001 PATH` | Adds extra natal evidence to a pending query. Use `--dated` for dated facts |
| `refs search "seventh house Venus"` | Searches the local notes |
| `refs get BPHS1:L000920 --context 1` | Reads the full indexed section and adjacent material |
| `validate --query Q0001` / `log --query Q0001` | Checks and saves a reading |
| `history --query Q0001 --full` | Retrieves the exact consultation |
| `remember --help` | Shows how to record an intake or other non-reading turn |

Pass `--chart ID` to target a specific native. The study recomputes at ±5 minutes by default, or ±15 minutes for an approximate birth time. Use `--birth-margin-minutes` when the stated uncertainty calls for a different test. Prefer `--date YYYY-MM-DD` using the user's local calendar date when asking about current conditions. For precise timing questions, supply `--start` and `--end`. A question naming a calendar year can infer that year's bounds.

Swiss Ephemeris data cover 1800–2399 for the default package. Some specialist calculations can still be unavailable for particular dates, locations, or missing inputs. Read the error and verdict fields described in the [output guide](docs/OUTPUT_CONTRACT.md). Dates near boundaries, high latitudes, historical timezone ambiguity, and approximate birth times call for extra care.

The approved corpus comprises nine local notes files covering BPHS, Brihat Jataka, Saravali, Jataka Parijata, Phaladeepika, and the Bhrigu compilation. [The book guide](instructions/BOOK_GUIDE.md) maps questions and techniques to the right passages. Extra Markdown can be indexed for review. Reading rules are limited to the approved files. Keep their original filenames and contents stable for saved citations.

When upgrading, repeat create using the original birth inputs to refresh older calculations. Start a new study for an unfinished query made before the current source policy. Completed consultations remain readable through history.

## Development

Use [the implementation plan](docs/02-Jyotish-AI-Implementation-Plan.md), [source audit](docs/01-Source-Availability-Audit.md), and [upstream integration matrix](docs/03-Upstream-Integration-Matrix.json) when working on the reading layer and agent interface. The matrix identifies upstream research by repository, commit, and file.

After setup, run `.venv/bin/python tests/run_tests.py` for the fast suite or add `--full` for the numerical integration tests. On Windows use `.venv/Scripts/python.exe`.
