"""
Extract per-movement data rows from Synchro "HCM Signalized/Unsignalized
Intersection Capacity Analysis" PDF reports.

Why position-based, not fixed-width text splitting:
Synchro's PDF text layer does not put values at fixed character columns —
a "1208" and a "89" both belong to a column but land at different text
offsets depending on digit width. Splitting on whitespace/columns breaks
easily. Instead, this script reads each word's actual (x, y) coordinates,
finds the 12 movement columns (EBL, EBT, EBR, WBL, WBT, WBR, NBL, NBT,
NBR, SBL, SBT, SBR) from the header row, and then assigns every value
below it to the column whose x-position it's closest to.

Usage:
    python extract_synchro_hcm.py input.pdf output.xlsx
"""

import sys
import re
import pdfplumber
import pandas as pd

MOVEMENTS = ["EBL", "EBT", "EBR", "WBL", "WBT", "WBR",
             "NBL", "NBT", "NBR", "SBL", "SBT", "SBR"]

ROW_TOLERANCE = 3.0   # points; words within this many pts of 'top' are same row
COL_TOLERANCE = 25.0  # points; max distance from a column center to count as a match


def group_words_into_rows(words):
    """Group words into visual rows based on their vertical position."""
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


def find_movement_columns(rows):
    """Find the header row listing EBL/EBT/.../SBR.
    Returns (col_centers, header_top) or (None, None) if not found."""
    for row in rows:
        texts = [w["text"] for w in row]
        if sum(1 for m in MOVEMENTS if m in texts) >= 8:  # allow a few missing
            col_centers = {w["text"]: w["x0"] for w in row if w["text"] in MOVEMENTS}
            header_top = row[0]["top"]
            return col_centers, header_top
    return None, None


def find_summary_start(rows):
    """Return the 'top' position where the 'Intersection Summary' section begins."""
    for row in rows:
        texts = " ".join(w["text"] for w in row)
        if "Intersection Summary" in texts:
            return row[0]["top"]
    return None


def extract_summary_section(rows, summary_top):
    """Parse the free-form 'label   value    label   value' summary rows
    that appear below the movement table (e.g. HCM 2000 Control Delay,
    Actuated Cycle Length, ICU Level of Service, etc.)."""
    summary = {}
    for row in rows:
        if row[0]["top"] <= summary_top:
            continue
        row_sorted = sorted(row, key=lambda w: w["x0"])
        texts = [w["text"] for w in row_sorted]
        joined = " ".join(texts)
        if joined.strip() in ("Intersection Summary",) or joined.startswith("c "):
            continue
        # A value token: numeric (with optional %, decimal), or a single
        # letter A-F grade.
        value_idxs = [i for i, t in enumerate(texts)
                      if re.match(r"^-?\d+(\.\d+)?%?$", t) or re.match(r"^[A-F]$", t)]
        if not value_idxs:
            continue
        # Split row into (label, value) pairs using value token positions as
        # anchors; everything since the previous anchor (or row start) up to
        # (not including) the value token is that value's label.
        prev_end = 0
        for vi in value_idxs:
            label = " ".join(texts[prev_end:vi]).strip()
            value = texts[vi]
            if label:
                summary[label] = value
            prev_end = vi + 1
    return summary


def assign_to_column(word_x, col_centers):
    """Return the movement name whose column center is closest to word_x."""
    best_move, best_dist = None, None
    for move, cx in col_centers.items():
        dist = abs(word_x - cx)
        if best_dist is None or dist < best_dist:
            best_move, best_dist = move, dist
    if best_dist is not None and best_dist <= COL_TOLERANCE:
        return best_move
    return None


def extract_page_table(page, col_centers, header_top):
    """Extract {row_label: {movement: value}} for one page given known columns.

    Label vs. value is decided purely by horizontal position, not by what the
    text looks like -- some labels (e.g. "v/s Ratio Prot") end in words like
    "Prot"/"Perm" that are also legitimate data values elsewhere (e.g. Turn
    Type row), so content-based heuristics misclassify them. Anything left of
    the leftmost movement column (minus a safety margin) is the label; the
    rest of the row's tokens are matched to their nearest column.
    """
    label_cutoff = min(col_centers.values()) - 40
    rows = group_words_into_rows(page.extract_words())
    data = {}
    for row in rows:
        row_sorted = sorted(row, key=lambda w: w["x0"])
        if abs(row_sorted[0]["top"] - header_top) <= ROW_TOLERANCE:
            continue  # skip the movement header row itself
        label_words = [w["text"] for w in row_sorted if w["x0"] < label_cutoff]
        value_words = [w for w in row_sorted if w["x0"] >= label_cutoff]
        label = " ".join(label_words).strip()
        if not label:
            continue
        row_values = {}
        for w in value_words:
            col = assign_to_column(w["x0"], col_centers)
            if col:
                row_values.setdefault(col, w["text"])
        if row_values:
            data[label] = row_values
    return data


def extract_synchro_pdf(pdf_path):
    """
    Returns a list of (movement_df, summary_dict) tuples, one per
    intersection/page found. movement_df has movements as columns and
    metric names as the row index; summary_dict holds the intersection-level
    summary stats (HCM Control Delay, LOS, Cycle Length, etc.).
    """
    results = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            rows = group_words_into_rows(page.extract_words())
            col_centers, header_top = find_movement_columns(rows)
            if not col_centers:
                continue  # not an HCM movement table page, skip

            summary_top = find_summary_start(rows)
            # Restrict movement-table rows to the region above the summary
            # section (if present) so summary rows don't get pulled into the
            # per-movement table by mistake.
            table_rows = [r for r in rows
                          if summary_top is None or r[0]["top"] < summary_top]

            page_data = {}
            label_cutoff = min(col_centers.values()) - 40
            for row in table_rows:
                row_sorted = sorted(row, key=lambda w: w["x0"])
                if abs(row_sorted[0]["top"] - header_top) <= ROW_TOLERANCE:
                    continue
                label_words = [w["text"] for w in row_sorted if w["x0"] < label_cutoff]
                value_words = [w for w in row_sorted if w["x0"] >= label_cutoff]
                label = " ".join(label_words).strip()
                if not label:
                    continue
                row_values = {}
                for w in value_words:
                    col = assign_to_column(w["x0"], col_centers)
                    if col:
                        row_values.setdefault(col, w["text"])
                if row_values:
                    page_data[label] = row_values

            df = pd.DataFrame(page_data).T
            df = df.reindex(columns=[m for m in MOVEMENTS if m in df.columns])

            summary = extract_summary_section(rows, summary_top) if summary_top else {}

            results.append((df, summary))
    return results


def main():
    if len(sys.argv) < 3:
        print("Usage: python extract_synchro_hcm.py input.pdf output.xlsx")
        sys.exit(1)

    pdf_path, out_path = sys.argv[1], sys.argv[2]
    results = extract_synchro_pdf(pdf_path)

    if not results:
        print("No HCM movement tables found in this PDF.")
        sys.exit(1)

    with pd.ExcelWriter(out_path) as writer:
        for i, (df, summary) in enumerate(results, start=1):
            df.to_excel(writer, sheet_name=f"Intersection_{i}")
            if summary:
                summary_df = pd.DataFrame(
                    list(summary.items()), columns=["Metric", "Value"]
                )
                summary_df.to_excel(
                    writer, sheet_name=f"Intersection_{i}_Summary", index=False
                )

    print(f"Extracted {len(results)} intersection table(s) -> {out_path}")


if __name__ == "__main__":
    main()
