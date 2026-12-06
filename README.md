# Influent-to-Effluent Temperature Change in Small Wastewater Package Plants

Engineering Data Analytics Web Application (Computer Programming 1 final project)

- **Student:** Mejos, TUPM-26-3605
- **Topic ID:** IND-03 (Pillar 5 Industrial Process and Waste, Concept 03 Effluent Cooling Rates)
- **Instructor:** Engr. Gilfred Allen M. Madrigal
- **Research question:** How much does water temperature change between matched
  influent and effluent samples at small package plants, and does the change differ
  by season, plant or air temperature?

## Dataset
- **Name:** Wastewater influent and effluent concentrations from on-site package plants in Northern Sweden and Finland
- **URL:** https://researchdata.se/en/catalogue/dataset/2023-17-1/1
- **License:** https://creativecommons.org/licenses/by/4.0/
- **File used:** `data/Wastewater_package_plants.xlsx`, sheet "Wastewater parameters"
- **Variables:** Facility, Date_sampling, Wastewater_type (IN/EFF), Air temperature (deg C), Wastewater temperature (deg C)
- **Unique filter:** set in `config.py` (`FILTER_FACILITIES`, `FILTER_START`, `FILTER_END`). *(write your approved filter here)*
- **Pairing rule:** each influent sample is matched to the next effluent sample of the same facility, 0 to 3 days later; each effluent sample is used once.
- **Comparison groups:** Cold (Nov-Mar) and Warm (Apr-Oct), by influent sampling month.

## What was kept from Activity 10 and what is new
**Kept:** Flask app structure (`app.py`, `models.py`, `forms.py`, `templates/`, `static/`), `User` model,
Flask-WTF forms with validation, Flask-SQLAlchemy with SQLite, Flask-Login, password hashing with werkzeug,
`base.html` layout and navigation, the `@login_required` protected-page pattern, the Activity 10 colours.

**New:** `analysis.py` data pipeline (NumPy statistics), `config.py`, animated Sign In / Sign Up / Sign Out
pages (`static/css/auth.css`), research dashboard, dataset view, Run Analysis button, protected output files,
password confirmation, POST-only sign out with CSRF token, friendly error pages.
The Student list pages of Activity 10 were replaced by the research dashboard and dataset view.

## Setup (Windows PowerShell)
```powershell
cd EDS_TUPM-26-3605_Mejos
py -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

## Secret key
The secret key is **not** in the source code.
- Easiest: do nothing. On first run the app makes a random key and saves it in `instance/secret_key.txt`
  (this folder is ignored by Git).
- Or set your own key before running:
```powershell
$env:SECRET_KEY = "put-a-long-random-value-here"
```

## Database
The accounts database is created automatically and starts **empty**: `instance/app.db`.
Delete `instance/app.db` to reset all accounts.

## Run the application
```powershell
py app.py
```
Open http://127.0.0.1:5000/

## Create an account and sign in
1. Click **Sign Up**, enter an email, a password (8 to 64 characters) and the same password again.
2. Click **Sign In** and enter the same email and password. You are taken to the research dashboard.
3. Click **Sign Out** (top right). The animated confirmation page has a link back to Sign In.
Opening `/dashboard` while signed out sends you to Sign In.

## Regenerate the analysis
- In the app: open **Dashboard** and press **Run Analysis** (about 10 seconds).
- From the terminal: `py analysis.py` (writes the same files).

Outputs are written to:
- `data/cleaned_data.csv` (cleaned data)
- `outputs/static/` (3 PNG graphs)
- `outputs/animations/` (2 MP4 animations)
- `outputs/tables/` (statistics, pairs, cleaning log, `results.json`)

All files in `outputs/` are served only to signed-in users (`/research-files/...`).
The public `static/` folder holds only CSS and images. Put your logo at `static/images/TUP.png`.

## Visualization playback
On the dashboard, each animation is a video with Play/Pause and a time bar.
The MP4 files use H.264 and play in current Chrome, Edge and Firefox.
To make new MP4 files, **Run Analysis** needs ffmpeg. `pip install -r requirements.txt` installs
`imageio-ffmpeg`, which brings its own copy, so you do not need to install ffmpeg yourself.
If you still see "ffmpeg was not found", run `pip install imageio-ffmpeg` and restart the app.
The saved MP4 files in `outputs/animations/` play without ffmpeg.

## Known limitations
- Small sample: only a few pairs for some plants; the cold-season group is small.
- No flow or retention time in the data, so results are temperature differences in deg C, not rates per hour.
- The effluent sample is sometimes taken a day after the influent sample.
- Associations do not show cause and effect; a statistical outlier is not automatically a fault.
- Processing time and tests depend on the computer used; see the dashboard for the last measured times.