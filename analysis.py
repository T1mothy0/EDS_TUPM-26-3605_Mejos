"""Data pipeline for IND-03 (influent-to-effluent temperature change).
 
Stages: 1 Load, 2 Standardize, 3 Filter, 4 Clean, 5 Analyze,
        6 Visualize, 7 (Present is done by Flask), 8 Export.
 
This file has no Flask code. The web app only calls run_analysis().
"""
import datetime
import json
import os
import time
 
import numpy as np
import pandas as pd
import matplotlib
 
matplotlib.use("Agg")  # draw without a window
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation, FFMpegWriter
 
import config
 
 
class PipelineError(Exception):
    """Readable error for expected data problems."""
 
 
# ----------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------
def add_log(log, stage, message, count=None, key=None):
    """Add one line to the cleaning log. The key is used for the summary cards."""
    log.append({"stage": stage, "message": message, "count": count, "key": key})
 
 
def parse_date(value):
    """Turn text, Excel date, or Excel serial number into a Timestamp."""
    if isinstance(value, (datetime.datetime, pd.Timestamp)):
        return pd.Timestamp(value)
    if isinstance(value, (int, float)) and not pd.isna(value):
        return pd.Timestamp("1899-12-30") + pd.Timedelta(days=float(value))
    if isinstance(value, str):
        return pd.to_datetime(value.strip(), format="%d/%m/%Y", errors="coerce")
    return pd.NaT
 
 
# ----------------------------------------------------------------------
# Stage 1: Load
# ----------------------------------------------------------------------
def load_data(path=config.RAW_FILE):
    """Read the raw Excel sheet and check that the required columns exist."""
    if not os.path.exists(path):
        raise PipelineError("Data file not found: " + path)
    try:
        raw = pd.read_excel(path, sheet_name=config.RAW_SHEET, header=1)
    except ValueError as error:
        raise PipelineError("Cannot read sheet '" + config.RAW_SHEET + "': " + str(error))
 
    raw.columns = [str(name).strip() for name in raw.columns]
    missing = [name for name in config.REQUIRED_COLUMNS if name not in raw.columns]
    if missing:
        raise PipelineError("Missing required columns: " + ", ".join(missing))
 
    df = raw[config.REQUIRED_COLUMNS].copy()
    df["Excel_row"] = df.index + 3  # data starts on Excel row 3
    # keep only sample rows (IN or EFF); notes at the bottom are dropped
    df = df[df["Wastewater_type"].isin(["IN", "EFF"])].copy()
    df = df.reset_index(drop=True)
    df.columns = ["Facility", "Date_raw", "Type", "Air_C", "Water_C", "Excel_row"]
    return df
 
 
# ----------------------------------------------------------------------
# Stage 2: Standardize
# ----------------------------------------------------------------------
def standardize(df, log):
    """Convert dates and numbers. Record every failed conversion."""
    df = df.copy()
    add_log(log, "Standardize", "Sample rows read (IN and EFF)", len(df),
            key="rows_read")
 
    df["Date"] = df["Date_raw"].apply(parse_date)
    bad_dates = int(df["Date"].isna().sum())
    add_log(log, "Standardize", "Dates that could not be converted", bad_dates,
            key="date_failures")
 
    # A year after the last valid year is a typing error (example: 2029).
    # Use the year of the row before it for the same facility.
    fixes = 0
    last_year = {}
    for index in df.index:
        facility = df.at[index, "Facility"]
        date = df.at[index, "Date"]
        if pd.isna(date):
            continue
        if date.year > config.LAST_VALID_YEAR and facility in last_year:
            df.at[index, "Date"] = date.replace(year=last_year[facility])
            fixes += 1
            add_log(log, "Standardize",
                    "Year fixed in Excel row " + str(df.at[index, "Excel_row"])
                    + " (" + facility + "): " + str(date.date())
                    + " -> " + str(df.at[index, "Date"].date()), 1)
        else:
            last_year[facility] = date.year
    add_log(log, "Standardize", "Dates with typing-error year fixed", fixes,
            key="date_fixes")
 
    # numbers: NM (not measured) and blanks become NaN
    for column in ["Air_C", "Water_C"]:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    nm_count = int(df["Water_C"].isna().sum())
    add_log(log, "Standardize",
            "Water temperature values not numeric (NM or blank)", nm_count,
            key="nm_values")
 
    df = df[df["Date"].notna()].copy()
    return df
 
 
# ----------------------------------------------------------------------
# Stage 3: Filter
# ----------------------------------------------------------------------
def apply_filter(df, log):
    """Apply the approved unique filter: facilities and date range."""
    start = pd.Timestamp(config.FILTER_START)
    end = pd.Timestamp(config.FILTER_END)
    keep = df["Facility"].isin(config.FILTER_FACILITIES)
    add_log(log, "Filter", "Rows removed by facility filter ("
            + ", ".join(config.FILTER_FACILITIES) + " kept)", int((~keep).sum()),
            key="filter_facility_removed")
    df = df[keep]
    keep = (df["Date"] >= start) & (df["Date"] <= end)
    add_log(log, "Filter", "Rows removed by date filter ("
            + config.FILTER_START + " to " + config.FILTER_END + ")",
            int((~keep).sum()), key="filter_date_removed")
    df = df[keep].copy()
    add_log(log, "Filter", "Rows kept after filter", len(df),
            key="rows_after_filter")
    return df
 
 
# ----------------------------------------------------------------------
# Stage 4: Clean
# ----------------------------------------------------------------------
def clean_data(df, log):
    """Remove missing and invalid temperatures and true duplicate rows."""
    df = df.copy()
 
    missing = df["Water_C"].isna()
    add_log(log, "Clean", "Rows removed: water temperature missing (not measured)",
            int(missing.sum()), key="missing_removed")
    df = df[~missing]
 
    invalid = (df["Water_C"] < config.TEMP_MIN) | (df["Water_C"] > config.TEMP_MAX)
    add_log(log, "Clean", "Rows removed: temperature outside "
            + str(config.TEMP_MIN) + " to " + str(config.TEMP_MAX) + " C",
            int(invalid.sum()), key="invalid_removed")
    df = df[~invalid]
 
    duplicate = df.duplicated(["Facility", "Date", "Type", "Water_C", "Air_C"])
    add_log(log, "Clean", "Rows removed: true duplicate records",
            int(duplicate.sum()), key="duplicates_removed")
    df = df[~duplicate]
 
    add_log(log, "Clean", "Rows kept after cleaning", len(df),
            key="rows_after_clean")
    return df.reset_index(drop=True)
 
 
def make_pairs(df, log):
    """Match each influent sample with the next effluent sample.
 
    Rule: same facility, effluent date is 0 to MAX_PAIR_LAG_DAYS days after
    the influent date, and each effluent sample is used only once.
    """
    rows = []
    unpaired_in = 0
    used_eff = 0
    for facility in sorted(df["Facility"].unique()):
        part = df[df["Facility"] == facility]
        influent = part[part["Type"] == "IN"].sort_values("Date")
        effluent = part[part["Type"] == "EFF"].sort_values("Date")
        used = []
        for in_index, in_row in influent.iterrows():
            best = None
            best_lag = None
            for eff_index, eff_row in effluent.iterrows():
                if eff_index in used:
                    continue
                lag = (eff_row["Date"] - in_row["Date"]).days
                if 0 <= lag <= config.MAX_PAIR_LAG_DAYS:
                    if best_lag is None or lag < best_lag:
                        best = eff_index
                        best_lag = lag
            if best is None:
                unpaired_in += 1
                continue
            used.append(best)
            eff_row = effluent.loc[best]
            rows.append({
                "Facility": facility,
                "Date_in": in_row["Date"],
                "Date_eff": eff_row["Date"],
                "Lag_days": best_lag,
                "Temp_in_C": in_row["Water_C"],
                "Temp_eff_C": eff_row["Water_C"],
                "Delta_C": eff_row["Water_C"] - in_row["Water_C"],
                "Air_C": in_row["Air_C"],
            })
        used_eff += len(used)
 
    pairs = pd.DataFrame(rows)
    if len(pairs) == 0:
        raise PipelineError("No influent/effluent pairs found. "
                            "Check the filter or the pairing rule.")
    pairs = pairs.sort_values("Date_in").reset_index(drop=True)
 
    # season group from the influent sampling month
    months = pairs["Date_in"].dt.month
    pairs["Season"] = np.where((months >= 4) & (months <= 10),
                               "Warm (Apr-Oct)", "Cold (Nov-Mar)")
 
    total_eff = int((df["Type"] == "EFF").sum())
    add_log(log, "Clean", "Influent/effluent pairs made (lag 0 to "
            + str(config.MAX_PAIR_LAG_DAYS) + " days)", len(pairs), key="pairs")
    add_log(log, "Clean", "Influent rows without a pair", unpaired_in,
            key="unpaired_in")
    add_log(log, "Clean", "Effluent rows without a pair", total_eff - used_eff,
            key="unpaired_eff")
    return pairs
 
 
# ----------------------------------------------------------------------
# Stage 5: Analyze (NumPy)
# ----------------------------------------------------------------------
def describe(values):
    """Descriptive statistics with NumPy.
 
    Variance and standard deviation are SAMPLE values (ddof=1).
    Skewness is the Fisher-Pearson g1: mean((x-m)^3) / mean((x-m)^2)^1.5
    """
    x = np.asarray(values, dtype=float)
    n = len(x)
    if n < 2:
        raise PipelineError("Not enough data for statistics (need at least 2 values).")
    mean = np.mean(x)
    m2 = np.mean((x - mean) ** 2)
    m3 = np.mean((x - mean) ** 3)
    q1, q3 = np.percentile(x, [25, 75])
    return {
        "n": n,
        "mean": float(mean),
        "median": float(np.median(x)),
        "std": float(np.std(x, ddof=1)),
        "variance": float(np.var(x, ddof=1)),
        "min": float(np.min(x)),
        "max": float(np.max(x)),
        "range": float(np.max(x) - np.min(x)),
        "q1": float(q1),
        "q3": float(q3),
        "iqr": float(q3 - q1),
        "skewness": float(m3 / m2 ** 1.5) if m2 > 0 else float("nan"),
    }
 
 
def correlation(a, b):
    """Pearson r with NumPy. Not calculated when a variable is constant."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if len(a) < 3 or np.std(a) == 0 or np.std(b) == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])
 
 
def compute_stats(pairs, log):
    """Compute all required statistics from the cleaned, filtered pairs."""
    results = {}
 
    # descriptive statistics for four variables
    variables = {
        "Delta_C": "Temperature change (effluent - influent), C",
        "Temp_in_C": "Influent temperature, C",
        "Temp_eff_C": "Effluent temperature, C",
        "Air_C": "Air temperature, C",
    }
    table = []
    for column, label in variables.items():
        row = describe(pairs[column])
        row["variable"] = label
        table.append(row)
    results["descriptive"] = table
 
    # IQR outlier rule on the temperature change
    delta = pairs["Delta_C"].to_numpy()
    d = describe(delta)
    low = d["q1"] - 1.5 * d["iqr"]
    high = d["q3"] + 1.5 * d["iqr"]
    flagged = (delta < low) | (delta > high)
    pairs["Outlier_flag"] = flagged
    results["outliers"] = {
        "rule": "IQR rule: below Q1 - 1.5*IQR or above Q3 + 1.5*IQR",
        "lower_limit": float(low),
        "upper_limit": float(high),
        "flagged_count": int(flagged.sum()),
    }
    add_log(log, "Analyze", "Delta T outliers flagged (kept in the data)",
            int(flagged.sum()), key="outliers")
 
    # correlation
    results["correlation"] = {
        "delta_vs_air": correlation(pairs["Delta_C"], pairs["Air_C"]),
        "influent_vs_effluent": correlation(pairs["Temp_in_C"], pairs["Temp_eff_C"]),
        "method": "Pearson r (linear relationship only; not causation)",
    }
 
    # group comparison: warm and cold sampling periods
    groups = []
    for name in ["Cold (Nov-Mar)", "Warm (Apr-Oct)"]:
        part = pairs[pairs["Season"] == name]
        if len(part) >= 2:
            row = describe(part["Delta_C"])
            row["group"] = name
            groups.append(row)
    results["groups"] = groups
    if len(groups) == 2:
        results["group_difference_mean_C"] = groups[1]["mean"] - groups[0]["mean"]
 
    # per-facility summary
    facility_rows = []
    for facility in sorted(pairs["Facility"].unique()):
        part = pairs[pairs["Facility"] == facility]
        facility_rows.append({
            "facility": facility,
            "pairs": len(part),
            "mean_delta_C": float(np.mean(part["Delta_C"])),
            "mean_influent_C": float(np.mean(part["Temp_in_C"])),
            "mean_effluent_C": float(np.mean(part["Temp_eff_C"])),
        })
    results["facilities"] = facility_rows
 
    results["n_pairs"] = len(pairs)
    results["date_start"] = str(pairs["Date_in"].min().date())
    results["date_end"] = str(pairs["Date_in"].max().date())
    return results
 
 
# ----------------------------------------------------------------------
# Stage 6: Visualize
# ----------------------------------------------------------------------
def make_static_graphs(pairs, stats):
    """Make three different static graphs and save them as PNG."""
    os.makedirs(config.OUT_STATIC, exist_ok=True)
    files = []
    d = stats["descriptive"][0]
 
    # Graph 1: histogram (question: how big and how spread out is delta T?)
    fig, ax = plt.subplots(figsize=(8, 5), dpi=120)
    ax.hist(pairs["Delta_C"], bins=12, color="#2a7ab0", edgecolor="white")
    ax.axvline(d["mean"], color="#c0392b", linestyle="--",
               label="Mean = %.2f C" % d["mean"])
    ax.axvline(d["median"], color="#27ae60", linestyle=":",
               label="Median = %.2f C" % d["median"])
    ax.set_title("Graph 1: Temperature change from influent to effluent (n = %d)" % d["n"])
    ax.set_xlabel("Delta T = effluent - influent (C)")
    ax.set_ylabel("Number of sample pairs")
    ax.legend()
    fig.tight_layout()
    path = os.path.join(config.OUT_STATIC, "graph1_histogram_delta_t.png")
    fig.savefig(path)
    plt.close(fig)
    files.append(path)
 
    # Graph 2: boxplot by season (question: does delta T differ by season?)
    fig, ax = plt.subplots(figsize=(8, 5), dpi=120)
    names = ["Cold (Nov-Mar)", "Warm (Apr-Oct)"]
    data = []
    labels = []
    for name in names:
        values = pairs.loc[pairs["Season"] == name, "Delta_C"].to_numpy()
        if len(values) > 0:
            data.append(values)
            labels.append("%s\nn = %d" % (name, len(values)))
    ax.boxplot(data, tick_labels=labels, showmeans=True)
    ax.axhline(0, color="gray", linewidth=0.8)
    ax.set_title("Graph 2: Temperature change by sampling season")
    ax.set_ylabel("Delta T = effluent - influent (C)")
    fig.tight_layout()
    path = os.path.join(config.OUT_STATIC, "graph2_boxplot_by_season.png")
    fig.savefig(path)
    plt.close(fig)
    files.append(path)
 
    # Graph 3: scatter with line (question: is delta T related to air temperature?)
    fig, ax = plt.subplots(figsize=(8, 5), dpi=120)
    ax.scatter(pairs["Air_C"], pairs["Delta_C"], color="#8e44ad", alpha=0.8)
    r = stats["correlation"]["delta_vs_air"]
    if not np.isnan(r):
        slope, intercept = np.polyfit(pairs["Air_C"], pairs["Delta_C"], 1)
        xs = np.linspace(pairs["Air_C"].min(), pairs["Air_C"].max(), 50)
        ax.plot(xs, slope * xs + intercept, color="#c0392b",
                label="Line fit, r = %.2f" % r)
        ax.legend()
    ax.axhline(0, color="gray", linewidth=0.8)
    ax.set_title("Graph 3: Temperature change and air temperature")
    ax.set_xlabel("Air temperature at sampling (C)")
    ax.set_ylabel("Delta T = effluent - influent (C)")
    fig.tight_layout()
    path = os.path.join(config.OUT_STATIC, "graph3_scatter_delta_vs_air.png")
    fig.savefig(path)
    plt.close(fig)
    files.append(path)
    return files
 
 
def save_video(figure, update, frames, path, fps):
    """Save an animation as browser-friendly MP4 (H.264)."""
    animation = FuncAnimation(figure, update, frames=frames, repeat=False)
    writer = FFMpegWriter(fps=fps, codec="libx264",
                          extra_args=["-pix_fmt", "yuv420p"])
    animation.save(path, writer=writer)
    plt.close(figure)
 
 
def check_ffmpeg():
    """Make sure ffmpeg (the MP4 writer) can be found, before any work starts.
 
    It uses ffmpeg from the computer if there is one. If not, it tries the
    copy that comes with the pip package imageio-ffmpeg.
    """
    if FFMpegWriter.isAvailable():
        return
    try:
        import imageio_ffmpeg
        matplotlib.rcParams["animation.ffmpeg_path"] = imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass
    if not FFMpegWriter.isAvailable():
        raise PipelineError(
            "ffmpeg was not found, so the MP4 animations cannot be made. "
            "Fix: run  pip install imageio-ffmpeg  in your virtual environment "
            "and restart the app. Your saved results were not changed.")
 
 
def make_animations(pairs):
    """Make two different animations (MP4)."""
    os.makedirs(config.OUT_ANIM, exist_ok=True)
    files = []
 
    # Animation 1: cumulative reveal of pairs in date order.
    # Frame variable = number of sample pairs shown so far (date order).
    low = min(pairs["Temp_in_C"].min(), pairs["Temp_eff_C"].min()) - 1
    high = max(pairs["Temp_in_C"].max(), pairs["Temp_eff_C"].max()) + 1
    fig1, ax1 = plt.subplots(figsize=(8, 5), dpi=100)
 
    def update1(frame):
        ax1.clear()
        shown = pairs.iloc[:frame + 1]
        ax1.plot([low, high], [low, high], color="gray", linestyle="--",
                 label="No change (effluent = influent)")
        ax1.scatter(shown["Temp_in_C"], shown["Temp_eff_C"], color="#2a7ab0")
        ax1.set_xlim(low, high)
        ax1.set_ylim(low, high)
        ax1.set_xlabel("Influent temperature (C)")
        ax1.set_ylabel("Effluent temperature (C)")
        ax1.set_title("Animation 1: pairs revealed in date order\n"
                      "Pair %d of %d | up to %s | running mean Delta T = %.2f C"
                      % (frame + 1, len(pairs),
                         shown["Date_in"].iloc[-1].date(),
                         shown["Delta_C"].mean()), fontsize=10)
        ax1.legend(loc="upper left")
 
    path = os.path.join(config.OUT_ANIM, "animation1_cumulative_pairs.mp4")
    save_video(fig1, update1, len(pairs), path, fps=4)
    files.append(path)
 
    # Animation 2: one frame per facility (group frames, not time frames).
    facilities = sorted(pairs["Facility"].unique())
    fig2, ax2 = plt.subplots(figsize=(8, 5), dpi=100)
 
    def update2(frame):
        ax2.clear()
        name = facilities[frame]
        part = pairs[pairs["Facility"] == name].sort_values("Date_in")
        ax2.plot(part["Date_in"], part["Temp_in_C"], "o-", color="#2a7ab0",
                 label="Influent")
        ax2.plot(part["Date_eff"], part["Temp_eff_C"], "s--", color="#c0392b",
                 label="Effluent")
        ax2.set_ylim(low, high)
        ax2.set_xlim(pairs["Date_in"].min() - pd.Timedelta(days=15),
                     pairs["Date_eff"].max() + pd.Timedelta(days=15))
        ax2.set_xlabel("Sampling date")
        ax2.set_ylabel("Water temperature (C)")
        ax2.set_title("Animation 2: facility %s (frame %d of %d)\n"
                      "%d pairs | mean Delta T = %.2f C"
                      % (name, frame + 1, len(facilities), len(part),
                         part["Delta_C"].mean()), fontsize=10)
        ax2.legend(loc="upper right")
        fig2.autofmt_xdate()
 
    path = os.path.join(config.OUT_ANIM, "animation2_by_facility.mp4")
    save_video(fig2, update2, len(facilities), path, fps=1)
    files.append(path)
    return files
 
 
# ----------------------------------------------------------------------
# Stage 8: Export
# ----------------------------------------------------------------------
def build_summary(log):
    """Collect the keyed counts of the cleaning log into one dictionary."""
    summary = {}
    for item in log:
        if item.get("key"):
            summary[item["key"]] = item["count"]
    return summary
 
 
def export_tables(df, pairs, stats, log, timing):
    """Save cleaned data, numerical results and the cleaning summary."""
    summary = build_summary(log)
    os.makedirs(config.OUT_TABLES, exist_ok=True)
    df.to_csv(config.CLEAN_FILE, index=False)
    pairs.to_csv(os.path.join(config.OUT_TABLES, "pairs.csv"), index=False)
    pd.DataFrame(stats["descriptive"]).to_csv(
        os.path.join(config.OUT_TABLES, "descriptive_statistics.csv"), index=False)
    pd.DataFrame(stats["groups"]).to_csv(
        os.path.join(config.OUT_TABLES, "group_comparison.csv"), index=False)
    pd.DataFrame(stats["facilities"]).to_csv(
        os.path.join(config.OUT_TABLES, "facility_summary.csv"), index=False)
    pd.DataFrame(log).to_csv(
        os.path.join(config.OUT_TABLES, "cleaning_summary.csv"), index=False)
    with open(os.path.join(config.OUT_TABLES, "results.json"), "w") as handle:
        json.dump({"stats": stats, "summary": summary,
                   "timing_seconds": timing}, handle, indent=2)
 
 
# ----------------------------------------------------------------------
# Read saved results (used by the Flask pages) and write interpretations
# ----------------------------------------------------------------------
def strength_word(r):
    """Words for the size of a Pearson r."""
    size = abs(r)
    if size < 0.2:
        return "very weak"
    if size < 0.4:
        return "weak"
    if size < 0.6:
        return "moderate"
    if size < 0.8:
        return "strong"
    return "very strong"
 
 
def interpret(stats, summary):
    """Write plain-language findings from the saved numbers (nothing hard-coded)."""
    d = stats["descriptive"][0]
    text = {}
 
    gap = abs(d["mean"] - d["median"])
    if gap < 0.1 * d["std"]:
        centre = "The mean and median are close, so a few extreme pairs do not pull the average much."
    elif d["mean"] > d["median"]:
        centre = "The mean is higher than the median, so some larger positive changes pull the mean up."
    else:
        centre = "The mean is lower than the median, so some larger negative changes pull the mean down."
    text["delta"] = (
        "Across %d matched influent/effluent pairs, the mean temperature change is "
        "%+.2f C and the median is %+.2f C (sample standard deviation %.2f C). %s "
        "A positive value means the effluent was warmer than the influent. "
        "These are observed sample values, not a cooling rate per hour."
        % (d["n"], d["mean"], d["median"], d["std"], centre))
 
    g = d["skewness"]
    if abs(g) < 0.5:
        shape = "roughly symmetric"
    elif g < 0:
        shape = "skewed to the left (a longer tail of cooling pairs)"
    else:
        shape = "skewed to the right (a longer tail of warming pairs)"
    text["distribution"] = (
        "Skewness g1 = %.2f, so the distribution is %s. The range is %.1f C "
        "and the interquartile range is %.2f C (Q1 = %.2f C, Q3 = %.2f C)."
        % (g, shape, d["range"], d["iqr"], d["q1"], d["q3"]))
 
    o = stats["outliers"]
    text["outliers"] = (
        "The IQR rule (limits %.2f C to %.2f C) flags %d of %d pairs. "
        "A flagged pair is only unusual in this sample. It may reflect a real "
        "operating event, a timing difference between the two samples, or a "
        "measurement issue. It is not automatically a fault. Flagged pairs "
        "were kept in the data." % (o["lower_limit"], o["upper_limit"],
                                    o["flagged_count"], d["n"]))
 
    c = stats["correlation"]
    r_air = c["delta_vs_air"]
    r_in = c["influent_vs_effluent"]
    parts = []
    if r_in == r_in:
        parts.append("Influent and effluent temperature have a %s %s linear "
                     "association (r = %.2f)." % (
                         strength_word(r_in),
                         "positive" if r_in > 0 else "negative", r_in))
    if r_air == r_air:
        parts.append("The temperature change and air temperature have a %s %s "
                     "linear association (r = %.2f)." % (
                         strength_word(r_air),
                         "positive" if r_air > 0 else "negative", r_air))
    parts.append("Pearson r only measures a straight-line association. It does "
                 "not show cause and effect, and the sample is small.")
    text["correlation"] = " ".join(parts)
 
    groups = stats["groups"]
    if len(groups) == 2:
        a, b = groups
        text["groups"] = (
            "%s: n = %d, mean change %+.2f C. %s: n = %d, mean change %+.2f C. "
            "The difference in means is %+.2f C. Group sizes are unequal and "
            "small, so this is a description of the sample, not a proof of a "
            "seasonal effect." % (a["group"], a["n"], a["mean"],
                                  b["group"], b["n"], b["mean"],
                                  b["mean"] - a["mean"]))
    else:
        text["groups"] = ("Two groups with at least 2 pairs each are needed "
                          "for the comparison. Check the filter.")
 
    text["animation1"] = (
        "Frame variable: the number of sample pairs shown so far, in influent "
        "sampling-date order (%s to %s). Both axes are influent and effluent "
        "water temperature in C, with the same fixed scale in every frame. "
        "Points near the dashed line mean little change between influent and "
        "effluent. The title shows the running mean of the change."
        % (stats["date_start"], stats["date_end"]))
    text["animation2"] = (
        "Frame variable: one frame per treatment facility (%d facilities). "
        "Each frame shows influent and effluent temperature in C against "
        "sampling date, with the same fixed scales in every frame. "
        "This is a group-by-group view, not a continuous time series."
        % len(stats["facilities"]))
    return text
 
 
def load_saved_results():
    """Read the last saved results. Return None if the pipeline was not run."""
    path = os.path.join(config.OUT_TABLES, "results.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path) as handle:
            saved = json.load(handle)
        saved["interpretation"] = interpret(saved["stats"], saved["summary"])
        saved["stamp"] = int(os.path.getmtime(path))
    except (OSError, ValueError, KeyError):
        return None
    return saved
 
 
def read_preview(path, rows):
    """Return (column names, list of row lists) for the first rows of a CSV."""
    if not os.path.exists(path):
        return [], []
    table = pd.read_csv(path).head(rows).round(2)
    return list(table.columns), table.astype(str).values.tolist()
 
 
def read_log():
    """Return the saved cleaning log as a list of dictionaries."""
    path = os.path.join(config.OUT_TABLES, "cleaning_summary.csv")
    if not os.path.exists(path):
        return []
    return pd.read_csv(path).fillna("").to_dict("records")
 
 
# ----------------------------------------------------------------------
# Run everything
# ----------------------------------------------------------------------
def run_analysis(make_animation_files=True):
    """Run the full pipeline and return a dictionary of results."""
    log = []
    timing = {}
    if make_animation_files:
        check_ffmpeg()  # stop early, before any saved file is changed
    start_all = time.perf_counter()
 
    t = time.perf_counter()
    df = load_data()
    timing["1 Load"] = time.perf_counter() - t
 
    t = time.perf_counter()
    df = standardize(df, log)
    timing["2 Standardize"] = time.perf_counter() - t
 
    t = time.perf_counter()
    df = apply_filter(df, log)
    timing["3 Filter"] = time.perf_counter() - t
 
    t = time.perf_counter()
    df = clean_data(df, log)
    pairs = make_pairs(df, log)
    timing["4 Clean"] = time.perf_counter() - t
 
    t = time.perf_counter()
    stats = compute_stats(pairs, log)
    timing["5 Analyze"] = time.perf_counter() - t
 
    t = time.perf_counter()
    static_files = make_static_graphs(pairs, stats)
    animation_files = make_animations(pairs) if make_animation_files else []
    timing["6 Visualize"] = time.perf_counter() - t
 
    t = time.perf_counter()
    timing["total"] = time.perf_counter() - start_all
    export_tables(df, pairs, stats, log, timing)
    timing["8 Export"] = time.perf_counter() - t
    timing["total"] = time.perf_counter() - start_all
 
    return {
        "log": log,
        "pairs": pairs,
        "stats": stats,
        "static_files": static_files,
        "animation_files": animation_files,
        "timing": timing,
        "rows_after_clean": len(df),
    }
 
 
if __name__ == "__main__":
    try:
        out = run_analysis()
    except PipelineError as error:
        print("PIPELINE ERROR:", error)
        raise SystemExit(1)
    for item in out["log"]:
        print("[%s] %s: %s" % (item["stage"], item["message"], item["count"]))
    print("Timing (s):", {k: round(v, 3) for k, v in out["timing"].items()})