import math

import pandas as pd

FIELDS = ["interval_start", "direction", "vehicle_class", "count"]
STEP = pd.Timedelta(minutes=15)
DEFAULTS = {"Motorcycle": 0.5, "Car": 1.0, "Bus": 3.0, "Truck": 3.0}


def example():
    slots = pd.date_range("2026-01-15 06:00", periods=48, freq=STEP)
    rows = []
    for i, slot in enumerate(slots):
        for j, direction in enumerate(("Northbound", "Southbound")):
            for k, vehicle in enumerate(DEFAULTS):
                wave = math.exp(-((i - 9 - 2*j) / 5)**2) + .8*math.exp(-((i - 39 + 2*j) / 6)**2)
                rows.append((slot, direction, vehicle, int((22 + 53*wave) / (1 + k*k) + (i + j + k) % 5)))
    return pd.DataFrame(rows, columns=FIELDS)


def normalize(raw):
    frame = raw.rename(columns=lambda name: str(name).strip().lower().replace(" ", "_"))
    if frame.columns.duplicated().any() or not set(FIELDS).issubset(frame.columns):
        raise ValueError("Use one column each for interval_start, direction, vehicle_class and count.")
    frame = frame[FIELDS].dropna(how="all").copy()
    if frame.empty or frame.isna().any().any():
        raise ValueError("Supply at least one row and fill in all four fields on every row.")
    values = frame.interval_start.map(str).str.strip()
    clock_only = values.str.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?")
    if clock_only.all():
        values = "2000-01-01 " + values
    elif clock_only.any():
        raise ValueError("Use either times only or full timestamps throughout the sheet.")
    stamp = pd.to_datetime(values, format="mixed", errors="coerce")
    if not pd.api.types.is_datetime64_any_dtype(stamp) or getattr(stamp.dtype, "tz", None) is not None:
        raise ValueError("Use local timestamps without time zones.")
    if stamp.isna().any() or (stamp != stamp.dt.floor(STEP)).any() or stamp.dt.normalize().nunique() != 1:
        raise ValueError("Use one survey day with interval starts on the quarter hour.")
    frame["interval_start"] = stamp
    for col in ["direction", "vehicle_class"]:
        frame[col] = frame[col].astype(str).str.strip()
        if frame[col].eq("").any():
            raise ValueError(f"Enter a value in each {col} cell.")
    counts = pd.to_numeric(frame["count"], errors="coerce")
    if not counts.map(lambda n: math.isfinite(n) and 0 <= n <= 1_000_000 and n % 1 == 0).all():
        raise ValueError("Counts must be whole numbers from 0 to 1,000,000.")
    frame["count"] = counts.astype("int64")
    if frame.duplicated(FIELDS[:-1]).any():
        raise ValueError("Use a single row per interval, direction and class. Combine duplicate rows first.")
    return frame


def calculate(frame, directions, classes, factors, start, end):
    keys = ["direction", "vehicle_class"]
    series = frame.loc[frame.direction.isin(directions) & frame.vehicle_class.isin(classes), keys].drop_duplicates()
    slots = pd.date_range(start, end, freq=STEP)
    expected = pd.DataFrame({"interval_start": slots}).merge(series, how="cross")
    detail = expected.merge(frame, on=["interval_start", *keys], how="left")
    detail["pcus"] = detail["count"] * detail.vehicle_class.map(factors)
    detail["missing"] = detail["count"].isna()
    groups = detail.groupby("interval_start")
    profile = groups[["count", "pcus"]].sum(min_count=1).reindex(slots)
    profile["missing"] = groups["missing"].sum().reindex(slots)
    complete = profile[["count", "pcus"]].where(profile["missing"].eq(0), axis=0)
    rolling = complete.rolling(4, min_periods=4).sum().dropna()
    peak = None
    if not rolling.empty:
        last = rolling["count"].idxmax()
        peak = (last - 3*STEP, last + STEP, int(rolling.at[last, "count"]), float(rolling.at[last, "pcus"]))
    return detail, profile, peak
