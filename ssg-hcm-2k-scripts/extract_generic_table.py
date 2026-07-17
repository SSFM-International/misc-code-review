"""
Generic position-based table extractor for PDFs where pdfplumber's
extract_tables() doesn't work (common in traffic-engineering software
reports like Synchro/SimTraffic, which have no real table borders/grid --
just carefully aligned text).

HOW IT WORKS
------------
1. You tell it the column header names to look for (e.g. the header row of
   your SimTraffic report -- something like
   ["Intersection", "Total Delay/Veh", "Denied Del/Veh", "Stops", ...]).
   You don't need real data for this, just the header text, which isn't
   sensitive.
2. It finds that header row in the PDF by text, records each header's
   x-position as a column center.
3. Every row below is split into "label" (the description on the left,
   e.g. an intersection or link name) and "values" (matched to the nearest
   header column by x-position), the same way as the Synchro HCM extractor.

This is the same technique as extract_synchro_hcm.py, just parameterized so
you can point it at a different report layout without rewriting the parsing
logic.

USAGE
-----
    python extract_generic_table.py input.pdf output.xlsx \
        --headers "Intersection" "Total Delay/Veh" "Denied Del/Veh" "Stops" "Fuel Used"

Adjust --label-margin if labels are getting cut off or values are getting
absorbed into the label (see README notes below).
"""

import sys
import argparse
import pdfplumber
import pandas as pd

ROW_TOLERANCE = 3.0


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


def find_header_row(rows, header_names):
    """Find a row containing (most of) the given header names.
    Returns (col_centers dict, header_top) or (None, None)."""
    best_row, best_score = None, 0
    for row in rows:
        row_text = " ".join(w["text"] for w in row)
        score = sum(1 for h in header_names if h.lower() in row_text.lower())
        if score > best_score:
            best_row, best_score = row, score
    if best_row is None or best_score < max(2, len(header_names) // 2):
        return None, None

    # Map each header name to an x-position by finding where its first word
    # starts in the row (headers can span multiple words/lines in the PDF,
    # so this is approximate -- verify against your actual report).
    col_centers = {}
    row_sorted = sorted(best_row, key=lambda w: w["x0"])
    used = set()
    for h in header_names:
        first_word = h.split()[0].lower()
        for w in row_sorted:
            if w["text"].lower().startswith(first_word) and w["x0"] not in used:
                col_centers[h] = w["x0"]
                used.add(w["x0"])
                break
    header_top = best_row[0]["top"]
    return col_centers, header_top


def assign_to_column(word_x, col_centers, tolerance=30.0):
    best_col, best_dist = None, None
    for col, cx in col_centers.items():
        dist = abs(word_x - cx)
        if best_dist is None or dist < best_dist:
            best_col, best_dist = col, dist
    if best_dist is not None and best_dist <= tolerance:
        return best_col
    return None


def extract_table(pdf_path, header_names, label_margin=40, col_tolerance=30):
    """Returns a list of DataFrames, one per page where the header was found."""
    tables = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            rows = group_words_into_rows(page.extract_words())
            col_centers, header_top = find_header_row(rows, header_names)
            if not col_centers:
                continue

            label_cutoff = min(col_centers.values()) - label_margin
            page_data = {}
            for row in rows:
                row_sorted = sorted(row, key=lambda w: w["x0"])
                if abs(row_sorted[0]["top"] - header_top) <= ROW_TOLERANCE:
                    continue  # skip header row itself
                label_words = [w["text"] for w in row_sorted if w["x0"] < label_cutoff]
                value_words = [w for w in row_sorted if w["x0"] >= label_cutoff]
                label = " ".join(label_words).strip()
                if not label:
                    continue
                row_values = {}
                for w in value_words:
                    col = assign_to_column(w["x0"], col_centers, col_tolerance)
                    if col:
                        # multiple words in one cell (e.g. "12.3 ft") -> join
                        row_values[col] = (row_values.get(col, "") + " " + w["text"]).strip()
                if row_values:
                    page_data[label] = row_values

            if page_data:
                df = pd.DataFrame(page_data).T
                df = df.reindex(columns=[h for h in header_names if h in df.columns])
                tables.append(df)
    return tables


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_pdf")
    parser.add_argument("output_xlsx")
    parser.add_argument("--headers", nargs="+", required=True,
                         help="Column header names to look for, in order, "
                              "e.g. --headers Intersection \"Total Delay/Veh\" Stops")
    parser.add_argument("--label-margin", type=float, default=40,
                         help="How far left of the first column a word must be "
                              "to count as part of the row label (default 40)")
    parser.add_argument("--col-tolerance", type=float, default=30,
                         help="Max distance (pts) a value can be from a column "
                              "center to be assigned to it (default 30)")
    args = parser.parse_args()

    tables = extract_table(args.input_pdf, args.headers,
                            args.label_margin, args.col_tolerance)

    if not tables:
        print("No matching table found. Try adjusting --headers to match the "
              "exact text in your PDF (check spelling/wording), or check "
              "--label-margin / --col-tolerance.")
        sys.exit(1)

    with pd.ExcelWriter(args.output_xlsx) as writer:
        for i, df in enumerate(tables, start=1):
            df.to_excel(writer, sheet_name=f"Table_{i}")

    print(f"Extracted {len(tables)} table(s) -> {args.output_xlsx}")


if __name__ == "__main__":
    main()
