"""
Extract per-lane data from SimTraffic "Lane by Lane" performance reports
(the table with a "Lane" row of directions like EB/WB/NB/SB, a "Movements
Served" row of L/T/R/TR below it, and metric rows like "Denied Del/Veh (s)"
and "Total Del/Veh (s)" underneath).

WHY THIS NEEDS ITS OWN SCRIPT (vs. extract_generic_table.py)
--------------------------------------------------------------
In this report, a single column is identified by TWO header rows stacked on
top of each other (direction + movement), and direction names repeat several
times across columns (e.g. four separate "EB" columns). A simple
"match this header text to a column" approach breaks on repeated names.
This script instead:

  1. Finds the "Lane" row and the "Movements Served" row directly below it.
  2. Uses each word's x-position in the "Movements Served" row as the
     canonical column position (most granular row).
  3. Matches each "Lane" direction word to the movement column(s) that sit
     under/near it (multiple movement columns can share one direction label,
     e.g. one "EB" spanning L/T/T/R).
  4. Builds a unique column label like "EB_L", "EB_T_1", "EB_T_2", "EB_R"
     (numbering duplicates so they don't collide).
  5. Matches an optional "All" summary column the same way.
  6. Extracts data rows (Denied Del/Veh (s), Total Del/Veh (s), etc.) below,
     matching each value to its nearest column by x-position -- the same
     coordinate-matching approach used in extract_synchro_hcm.py.
  7. Separately parses the "Total Network Performance" section, which is a
     simple label/value block (not per-lane), and is emitted as its own
     summary sheet.

Multiple intersections stacked on the same page (or across pages) are each
detected as their own "Lane" header block and extracted separately, labeled
Intersection_1, Intersection_2, etc. Rename them afterward in Excel since
the source PDF doesn't always repeat the intersection name next to each
table (a known gap flagged by the user).

USAGE
-----
    python extract_simtraffic_lane.py input.pdf output.xlsx

VALIDATION NOTE
---------------
This script was built and validated against a synthetic PDF constructed to
match the exact layout shown in the user's screenshots (same header
structure, placeholder numbers) since the real report contains private
project data that couldn't be shared. Run it on your real file and check
a handful of values against the source PDF by eye before trusting it fully
-- if anything looks off, the most likely culprit is --col-tolerance /
--label-margin style spacing assumptions not perfectly matching your
report's actual font/spacing.
"""

import sys
import re
import pdfplumber
import pandas as pd

ROW_TOLERANCE = 3.0
COL_TOLERANCE = 20.0


def group_words_into_rows(words):
    rows = []
    current_row = []
    current_top = None
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if current_top is None or abs(w["top"] - current_top) <= ROW_TOLERANCE:
            current_row.append(w)
            current_top = w["top"] if current_top is None else current_top
        else:
            rows.append(current_row)
            current_row = [w]
            current_top = w["top"]
    if current_row:
        rows.append(current_row)
    return rows


def find_lane_blocks(rows):
    """Find every ('Lane' header row, 'Movements Served' row) pair on the page.
    Returns a list of (lane_row, movement_row) tuples in top-to-bottom order."""
    blocks = []
    for i, row in enumerate(rows):
        texts = [w["text"] for w in row]
        if texts and texts[0] == "Lane":
            # Look for "Movements Served" in the next row or two
            for j in range(i + 1, min(i + 3, len(rows))):
                joined = " ".join(w["text"] for w in rows[j])
                if joined.startswith("Movements Served"):
                    blocks.append((row, rows[j]))
                    break
    return blocks


def build_column_labels(lane_row, movement_row):
    """Build unique column labels like 'EB_L', 'EB_T_1', 'EB_T_2', using the
    movement row's word positions as the canonical column x-centers, and
    matching each to the nearest direction label from the lane row above."""
    lane_words = [w for w in sorted(lane_row, key=lambda w: w["x0"]) if w["text"] != "Lane"]
    move_words = [w for w in sorted(movement_row, key=lambda w: w["x0"])
                  if w["text"] not in ("Movements", "Served")]

    col_centers = {}
    seen = {}
    for mv in move_words:
        # find nearest lane word by x-position
        nearest = min(lane_words, key=lambda lw: abs(lw["x0"] - mv["x0"]), default=None)
        direction = nearest["text"] if nearest and abs(nearest["x0"] - mv["x0"]) < 60 else "?"
        base_label = f"{direction}_{mv['text']}"
        if base_label in seen:
            seen[base_label] += 1
            label = f"{base_label}_{seen[base_label]}"
        else:
            seen[base_label] = 1
            label = base_label
        col_centers[label] = mv["x0"]

    # "All" summary column, if present -- usually appears as its own word
    # further right, not paired with a movement letter.
    all_words = [w for w in lane_words if w["text"] == "All"]
    if all_words:
        col_centers["All"] = all_words[0]["x0"]

    return col_centers


def assign_to_column(word_x, col_centers, tolerance=COL_TOLERANCE):
    best_col, best_dist = None, None
    for col, cx in col_centers.items():
        dist = abs(word_x - cx)
        if best_dist is None or dist < best_dist:
            best_col, best_dist = col, dist
    if best_dist is not None and best_dist <= tolerance:
        return best_col
    return None


def extract_lane_table(rows, lane_row, movement_row, col_centers, stop_top):
    """Extract data rows between the movement row and stop_top (exclusive)."""
    move_top = movement_row[0]["top"]
    label_cutoff = min(col_centers.values()) - 40
    data = {}
    for row in rows:
        top = row[0]["top"]
        if top <= move_top or (stop_top is not None and top >= stop_top):
            continue
        row_sorted = sorted(row, key=lambda w: w["x0"])
        label_words = [w["text"] for w in row_sorted if w["x0"] < label_cutoff]
        value_words = [w for w in row_sorted if w["x0"] >= label_cutoff]
        label = " ".join(label_words).strip()
        if not label:
            continue
        row_values = {}
        for w in value_words:
            col = assign_to_column(w["x0"], col_centers)
            if col:
                row_values[col] = w["text"]
        if row_values:
            data[label] = row_values
    return data


def extract_network_summary(rows):
    """Parse the 'Total Network Performance' label/value block, if present."""
    summary = {}
    start_top = None
    for row in rows:
        joined = " ".join(w["text"] for w in row)
        if "Total Network Performance" in joined:
            start_top = row[0]["top"]
            break
    if start_top is None:
        return summary
    for row in rows:
        if row[0]["top"] <= start_top:
            continue
        row_sorted = sorted(row, key=lambda w: w["x0"])
        texts = [w["text"] for w in row_sorted]
        value_idxs = [i for i, t in enumerate(texts) if re.match(r"^-?\d+(\.\d+)?%?$", t)]
        if not value_idxs:
            continue
        label = " ".join(texts[:value_idxs[0]]).strip()
        value = texts[value_idxs[0]]
        if label:
            summary[label] = value
    return summary


def find_network_summary_top(rows):
    for row in rows:
        joined = " ".join(w["text"] for w in row)
        if "Total Network Performance" in joined:
            return row[0]["top"]
    return None


def extract_simtraffic_pdf(pdf_path):
    """Returns (list of (label, DataFrame) per lane-block, network_summary dict)."""
    all_tables = []
    network_summary = {}
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            rows = group_words_into_rows(page.extract_words())
            blocks = find_lane_blocks(rows)
            if not blocks:
                continue
            block_tops = [b[0][0]["top"] for b in blocks]
            summary_top = find_network_summary_top(rows)
            for idx, (lane_row, movement_row) in enumerate(blocks):
                col_centers = build_column_labels(lane_row, movement_row)
                # stop at the next lane block's header, the network summary
                # section, or end of page -- whichever comes first
                candidates = [t for t in block_tops if t > lane_row[0]["top"]]
                if summary_top is not None:
                    candidates.append(summary_top)
                stop_top = min(candidates) if candidates else None
                table_data = extract_lane_table(rows, lane_row, movement_row,
                                                 col_centers, stop_top)
                if table_data:
                    df = pd.DataFrame(table_data).T
                    ordered_cols = list(dict.fromkeys(col_centers.keys()))
                    df = df.reindex(columns=[c for c in ordered_cols if c in df.columns])
                    all_tables.append(df)
            page_summary = extract_network_summary(rows)
            network_summary.update(page_summary)
    return all_tables, network_summary


def main():
    if len(sys.argv) < 3:
        print("Usage: python extract_simtraffic_lane.py input.pdf output.xlsx")
        sys.exit(1)

    pdf_path, out_path = sys.argv[1], sys.argv[2]
    tables, network_summary = extract_simtraffic_pdf(pdf_path)

    if not tables and not network_summary:
        print("No SimTraffic lane-by-lane tables found. Check that the PDF "
              "has a 'Lane' / 'Movements Served' header pair matching this "
              "report format.")
        sys.exit(1)

    with pd.ExcelWriter(out_path) as writer:
        for i, df in enumerate(tables, start=1):
            df.to_excel(writer, sheet_name=f"Intersection_{i}")
        if network_summary:
            pd.DataFrame(list(network_summary.items()),
                         columns=["Metric", "Value"]).to_excel(
                writer, sheet_name="Network_Summary", index=False)

    print(f"Extracted {len(tables)} lane table(s) -> {out_path}")
    print("NOTE: intersection names aren't in this report format, so tables "
          "are labeled Intersection_1, Intersection_2, etc. in the order "
          "they appear -- rename the sheets to match your actual "
          "intersections.")


if __name__ == "__main__":
    main()
