import pdfplumber
import traceback
import inspect
import re
from pathlib import Path

# Keep existing folder/file names so your filesystem paths don't break
pdf_folder = Path("pdf_invoices")
output_pdf_text = "all_texts.txt"
output_csv = "result.csv"

# Reset the text dump file
with open(output_pdf_text, "w", encoding="utf-8") as f:
    pass

out_lines = []
# CSV header translated to English (field order unchanged)
header = [
    'invoice_no', 'invoice_date', 'currency', 'customer_name',
    'product_name', 'product_code', 'quantity', 'unit_price', 'total_price'
]
out_lines.append(','.join(header))

def add_record(src_line, inv_no, inv_date, curr, customer, prod_name, prod_code, qty, unit_price, total_price):
    # Trim trailing "buc" from product names
    prod_name = re.sub(r'\s*\b(buc)\b\.?\s*$', '', prod_name, flags=re.I)
    out_lines.append(f"{inv_no},{inv_date},{curr},{customer},{prod_name},{prod_code},{qty},{unit_price},{total_price}")

pdf_files = list(pdf_folder.glob("*.pdf"))
total = len(pdf_files)
processed_invoice_numbers = set()

for idx, pdf_path in enumerate(pdf_files):
    try:
        with pdfplumber.open(pdf_path) as pdf:
            if not pdf.pages:
                out_lines.append(f'FILE NOT READABLE-A,{pdf_path.name}')
                continue

            # —— skip the whole file if an already-seen invoice number is detected ——
            first_page_text = pdf.pages[0].extract_text() or ""
            m0 = re.search(r"Seria.*?(\d+)", first_page_text)
            if m0:
                num = m0.group(1)
                if num in processed_invoice_numbers:
                    out_lines.append(f'duplicate file --->,{pdf_path.name}')
                    continue
                processed_invoice_numbers.add(num)

            for page in pdf.pages:

                chars = page.chars
                lines = {}
                for c in chars:
                    y = round(c['top'])  # group by y to rebuild rows
                    lines.setdefault(y, []).append(c)

                with open(output_pdf_text, "a", encoding="utf-8") as f:

                    page_text = ""
                    f.write(f"==== PDF: {pdf_path.name} / Page {page.page_number} ====\n")
                    for y in sorted(lines.keys()):
                        row = sorted(lines[y], key=lambda c: c['x0'])
                        prev_size = None
                        prev_x1 = None
                        run_text = ""
                        for ch in row:
                            prev_size = ch['size']
                            txt = ch['text']

                            # word-gap by x distance
                            if prev_x1 is not None:
                                gap = ch['x0'] - prev_x1
                                if gap > 1:
                                    run_text += " "
                            run_text += txt
                            prev_x1 = ch['x1']

                        if num == "1111110265":
                            print(run_text, "----", prev_size, "----", ch['text'])
                            input()

                        # filter out tiny 7pt metadata rows unless they start with product/code markers
                        if not (
                                not (
                                        run_text.lower().startswith("product")
                                        or run_text.lower().startswith("part no")
                                        or run_text.lower().startswith("part number")
                                        or run_text.lower().startswith("xxxxxxx")
                                )
                                and (
                                        prev_size == 7.000000000000057
                                        or (prev_size == 7.0 and ch['text'] not in ("l"))
                                )
                        ):
                            if num == "1110265":
                                print(run_text, "----", prev_size, "----", ch['text'])
                                input()

                            clean_line = (run_text
                                .replace(",", ".")
                                .replace(" ho ", " buc ")
                                .replace(" mt ", " buc ")
                                .replace(" MT ", " buc ")
                                .replace(" km ", " buc "))
                            f.write(clean_line + "\n")
                            page_text += clean_line + "\n"

                text = page_text.replace(",", ".").replace(" ho ", " buc ").replace(" km ", " buc ")

                currency = ""
                if re.search(r"-\s*eur\s*-", text, re.I):
                    currency = "Euro"
                elif re.search(r"-\s*lei\s*-", text, re.I):
                    currency = "Lei"

                invoice_no = None
                invoice_date = None
                customer_name = None
                unreadable = False

                if not text:
                    unreadable = True
                else:
                    for line in text.splitlines():
                        if line.strip().startswith(("Seria", "Series")):
                            m = re.search(r"(\d+)", line)
                            if m:
                                invoice_no = m.group(1)
                        if ("Data (zi/luna/an):" in line or "Date (day/month/year)" in line):
                            m = re.search(r"([0-9]{2}/[0-9]{2}/[0-9]{4})", line)
                            if m:
                                invoice_date = m.group(1)

                    # Try "Customer (Client):"
                    cust = re.search(r"Customer(?:\s*\(Client\))?\s*:\s*(.*)", text)
                    if cust:
                        customer_name = cust.group(1).strip().replace('\n', ' ')
                        # NOTE: in some PDFs this path isn't hit
                    else:
                        # Fallback: capture between "Client:" and "Reg./CIF"
                        cl = re.search(r"Client:(.*?)(Reg[ .]|CIF:)", text, re.DOTALL)
                        if cl:
                            customer_block = cl.group(1).strip()
                            line_list = [s.strip() for s in customer_block.splitlines() if s.strip()]

                            customer = line_list[0] if line_list else ""

                            # If a specific line matches, append the next line when it doesn't start with "Reg"
                            for i, line in enumerate(line_list):
                                if line == "DEMAR MACHINERY S.R.L." and i + 1 < len(line_list):
                                    next_line = line_list[i + 1]
                                    if not next_line.startswith("Reg"):
                                        customer += " " + next_line

                            customer = re.sub(r'\s{2,}', ' ', customer).strip()
                            customer_name = customer

                            if not invoice_no:
                                out_lines.append(f"INVOICE NUMBER NOT FOUND,{pdf_path.name}")
                                continue

                    lines_arr = text.splitlines()
                    start_idx = end_idx = None
                    i = 0

                    while i < len(lines_arr):
                        if re.match(r"^0\s+1\s+2\s+3\s+4", lines_arr[i].strip()):
                            start_idx = i + 1
                            for j in range(start_idx, len(lines_arr)):
                                if any(x in lines_arr[j] for x in ("Intocmit de", "Termen plata", "Exchange rate")):
                                    end_idx = j
                                    break
                            else:
                                end_idx = len(lines_arr)

                            items_section = lines_arr[start_idx:end_idx]
                            k = 0
                            last_item_idx = None

                            # Pair rows when code/qty/price line appears above the product name line
                            temp_line = None
                            temp_code = None
                            temp_qty = None
                            temp_unitp = None
                            temp_totalp = None

                            code_pattern = re.compile(
                                r"^(?:Product\s+Code|Product\s*code|Part\s+No|Part\s+Number)\s*:?\s*([A-Za-z0-9]+)(?:\s*buc)?$",
                                re.I
                            )

                            while k < len(items_section):
                                line = items_section[k]
                                line_clean = line.strip()

                                # --- PRODUCT NAME + CODE + PRICE AS 3-LINE BLOCK --- #
                                if (
                                        line_clean
                                        and not re.match(r"^\d", line_clean)  # product name should start with text
                                        and k + 2 < len(items_section)
                                ):
                                    line_next = items_section[k + 1].strip()
                                    line_next2 = items_section[k + 2].strip()
                                    # Code line
                                    m_code = re.match(
                                        r"^(?:Product\s+Code|Product\s*code|Part No|Part Number)\s*:?\s*([A-Za-z0-9]+)",
                                        line_next, re.I)
                                    # Qty/price line (e.g., 1 buc 1 8724.28 8724.28 1657.61)
                                    m_price = re.match(r"^(\d+)\s+buc\s+(\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)", line_next2)
                                    if m_code and m_price:
                                        product_name = line_clean
                                        product_code = m_code.group(1)
                                        qty = m_price.group(2)
                                        unit_price = m_price.group(3).replace(",", ".")
                                        total_price = m_price.group(4).replace(",", ".")
                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency, customer_name,
                                            product_name, product_code, qty, unit_price, total_price
                                        )
                                        last_item_idx = len(out_lines) - 1
                                        k += 3
                                        continue

                                # --- code-only lines; attach code to previous item
                                m_code_only = code_pattern.match(line)
                                if m_code_only:
                                    if last_item_idx is not None:
                                        parts = out_lines[last_item_idx].split(",")
                                        parts[5] = m_code_only.group(1)  # product_code column
                                        out_lines[last_item_idx] = ",".join(parts)
                                    k += 1
                                    continue

                                # pattern: numbers line + (k+1)=code line + (k+2)=buc
                                if (
                                        re.match(r"^\d+\s+\d+\s+[\d\.,]+\s+[\d\.,]+$", line_clean)
                                        and k + 2 < len(items_section)
                                ):
                                    code_line = items_section[k + 1].strip()
                                    buc_line = items_section[k + 2].strip().lower()
                                    m_code = re.match(
                                        r"^(?:Product\s+Code|Product\s*code|Part No|Part Number)\s*:?\s*([A-Za-z0-9]+)",
                                        code_line, re.I)
                                    if m_code and buc_line == "buc":
                                        product_name = items_section[k - 1].strip() if k - 1 >= 0 else ""
                                        product_code = m_code.group(1)
                                        qty = line_clean.split()[1]
                                        unit_price = line_clean.split()[2].replace(",", ".")
                                        total_price = line_clean.split()[3].replace(",", ".")
                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency, customer_name,
                                            product_name, product_code, qty, unit_price, total_price
                                        )
                                        last_item_idx = len(out_lines) - 1
                                        k += 3
                                        continue

                                # --- SPECIAL TYPE: PRODUCT NAME + 5 numbers in next line (no "buc") --- #
                                if (
                                        line_clean
                                        and not re.match(r"^\d", line_clean)
                                        and k + 1 < len(items_section)
                                ):
                                    line_next = items_section[k + 1].strip()
                                    m_special = re.match(
                                        r"^(-?\d+)\s+(-?\d+)\s+([\d.,-]+)\s+([\d.,-]+)\s+([\d.,-]+)$",
                                        line_next
                                    )
                                    keywords = ["buc", "Product Code", "Product code", "Part No", "Part Number"]
                                    third_ok = True
                                    if k + 2 < len(items_section):
                                        third_line = items_section[k + 2].strip().lower()
                                        if any(third_line.startswith(x.lower()) for x in keywords):
                                            third_ok = False
                                        if re.match(r"^\d", third_line):
                                            third_ok = False
                                    if m_special and third_ok:
                                        product_name = line_clean
                                        product_code = ''
                                        qty = m_special.group(2)
                                        unit_price = m_special.group(3).replace(",", ".")
                                        total_price = m_special.group(4).replace(",", ".")
                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency, customer_name,
                                            product_name, product_code, qty, unit_price, total_price
                                        )
                                        last_item_idx = len(out_lines) - 1
                                        k += 2
                                        continue

                                # 4-line pattern: qty/price + product name + "buc" + code
                                if k + 3 < len(items_section):
                                    line2 = items_section[k + 1].strip()
                                    line3 = items_section[k + 2].strip().lower()
                                    line4 = items_section[k + 3].strip()

                                    m_qty_price = re.match(r"^\d+\s+\d+\s+[\d.,]+\s+[\d.,]+\s+[\d.,]+", line)
                                    m_prod_code = re.match(
                                        r"^(Product\s+Code|Part\s+No|Part\s+Number)\s*:?\s*([A-Za-z0-9]+)",
                                        line4, re.I
                                    )

                                    if m_qty_price and line3 == "buc" and m_prod_code:
                                        product_name = line2
                                        qty = line.split()[1]
                                        unit_price = line.split()[2].replace(',', '.')
                                        total_price = line.split()[3].replace(',', '.')
                                        product_code = m_prod_code.group(2)

                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency,
                                            customer_name, product_name, product_code,
                                            qty, unit_price, total_price
                                        )
                                        k += 4

                                # --- 3-line block: (qty/price) + (product name) + (buc)
                                if k + 2 < len(items_section):
                                    product_code = ''
                                    advance = 3
                                    for offset in (3, 4, 5):
                                        if k + offset >= len(items_section):
                                            break
                                        candidate = items_section[k + offset].strip()
                                        m_code = re.match(
                                            r"^(?:Product\s*Code|Part\s+No|Part\s+Number)\s*:?\s*([A-Za-z0-9]+)",
                                            candidate, re.I
                                        )
                                        if m_code:
                                            product_code = m_code.group(1)
                                            advance = offset + 1
                                            break

                                    line0 = items_section[k].strip()
                                    line1 = items_section[k + 1].strip()
                                    line2 = items_section[k + 2].strip().lower()
                                    m_qty_price = re.match(
                                        r"^\d+\s+\d+\s+[\d.,]+\s+[\d.,]+\s+[\d.,]+",
                                        line0
                                    )

                                    if m_qty_price and line2 == "buc" and not re.match(
                                            r"(?i)^(product|part no|part number)", line1):
                                        product_name = line1
                                        qty = line0.split()[1]
                                        unit_price = line0.split()[2].replace(',', '.')
                                        total_price = line0.split()[3].replace(',', '.')

                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency,
                                            customer_name, product_name, product_code,
                                            qty, unit_price, total_price
                                        )
                                        k += 3
                                        continue

                                # --- SPECIAL: "1 buc ..." line possibly followed by Part Number
                                m_buc = re.match(r"^\d+\s+buc\s+(-?\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)", line, re.I)
                                if m_buc:
                                    product_name = ""
                                    if k - 1 >= 0:
                                        prev_line = items_section[k - 1].strip()
                                        if re.search(r"[A-Za-z]", prev_line) and not re.match(r"^\d+\s+buc\s+",
                                                                                              prev_line, re.I):
                                            product_name = prev_line
                                    if not product_name and temp_line:
                                        product_name = temp_line

                                    product_code = ''
                                    qty = m_buc.group(1)
                                    unit_price = m_buc.group(2)
                                    total_price = m_buc.group(3)

                                    for offset in (1, 2):
                                        if k + offset < len(items_section):
                                            m_part = re.match(
                                                r"^(?:Product\s+Code|Part\s+No|Part\s+Number)\s*:?\s*([A-Za-z0-9]+)",
                                                items_section[k + offset].strip(), re.I
                                            )
                                            if m_part:
                                                product_code = m_part.group(1)
                                                break

                                    add_record(
                                        inspect.currentframe().f_lineno,
                                        invoice_no, invoice_date, currency,
                                        customer_name, product_name, product_code,
                                        qty, unit_price, total_price
                                    )
                                    last_item_idx = len(out_lines) - 1
                                    k += 1
                                    continue

                                # cache a plausible product-name line for later pairing
                                if ("buc" not in line_clean.lower()
                                        and not line_clean.lower().startswith(("data", "discount"))):
                                    if re.search(r'[A-Za-zÀ-ÖØ-öø-ÿ]', line_clean):
                                        temp_line = line_clean

                                if (k + 1) < len(items_section):
                                    next_line = items_section[k + 1].strip()

                                    code_line_val = ''
                                    if re.match(r'(?i)^(product|part no|part number)', next_line):
                                        line_code_local = next_line.strip()
                                        stripped = re.sub(
                                            r'(?i)^(?:Product\s+Code|Part\s+No|Part\s+Number)\s*:?\s*',
                                            '', line_code_local
                                        )
                                        digits = re.findall(r'\d{5,}', re.sub(r'[A-Za-z]', '', stripped))
                                        if digits:
                                            code_line_val = digits[0]
                                        else:
                                            mpc = re.match(
                                                r"^(?:Product\s+Code|Part\s+No|Part\s+Number)\s*:?\s*([A-Za-z0-9]+)",
                                                line_code_local, re.I,
                                            )
                                            if mpc:
                                                code_line_val = mpc.group(1)

                                    m_detail = re.match(
                                        r"^\d+\s+Data\s+[0-9.]+\s+.*?\s+buc\s+(\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)",
                                        next_line
                                    )
                                    if m_detail:
                                        product_name = temp_line
                                        product_code = code_line_val
                                        qty = m_detail.group(1)
                                        unit_price = m_detail.group(2)
                                        total_price = m_detail.group(3)

                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency, customer_name,
                                            product_name, product_code, qty, unit_price, total_price
                                        )
                                        last_item_idx = len(out_lines) - 1
                                        k += 2
                                        continue

                                if re.match(r"^\d+\s+", line_clean):
                                    line_clean = re.sub(r"^\d+\s+", "", line_clean)

                                # skip lines that are just "buc"
                                if line.strip().lower() == 'buc':
                                    k += 1
                                    continue

                                # --- TRIAD: previous line product name + middle "number MODEL buc ..." + third line code-only
                                if (
                                        line_clean
                                        and not any(x in line_clean for x in
                                                    ['buc', 'Data', 'Product Code', 'Product code', 'Part No',
                                                     'Part Number', 'Reverse', 'Discount'])
                                        and k + 2 < len(items_section)
                                ):

                                    line_mid = items_section[k + 1].strip()
                                    line_code = items_section[k + 2].strip()

                                    m_mid = re.match(
                                        r"^(?:\d+\s+)?([A-Za-z0-9/\-_.]+)\s+buc\s+(\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)",
                                        line_mid
                                    )
                                    m_code_only = re.match(r"^(?=.*\d)[A-Za-z0-9]+$", line_code)
                                    if m_mid and m_code_only and not m_mid.group(1).isdigit():
                                        model_part = m_mid.group(1)
                                        qty = m_mid.group(2)
                                        unit_price = m_mid.group(3)
                                        total_price = m_mid.group(4)
                                        product_code = m_code_only.group(1)
                                        product_name = f"{line_clean} {model_part}"
                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency, customer_name,
                                            product_name, product_code, qty, unit_price, total_price
                                        )
                                        last_item_idx = len(out_lines) - 1
                                        k += 3
                                        continue

                                # --- PRODUCT NAME + next line "Product code : <code> <qty> <unit> <total>" (no 'buc')
                                if line_clean and k + 1 < len(items_section):
                                    nxt = items_section[k + 1].strip()
                                    m_pc_no_buc = re.match(
                                        r"^(?:\d+\s+)?Product\s*code\s*:?\s*([A-Za-z0-9]+)\s+"
                                        r"(\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)"
                                        r"(?:\s+[\d\-,.]+)?\s*$",  # optional VAT
                                        nxt, re.I)
                                    if m_pc_no_buc:
                                        product_name = line_clean
                                        product_code = m_pc_no_buc.group(1)
                                        qty = m_pc_no_buc.group(2)
                                        unit_price = m_pc_no_buc.group(3)
                                        total_price = m_pc_no_buc.group(4)

                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency, customer_name,
                                            product_name, product_code, qty, unit_price, total_price
                                        )
                                        last_item_idx = len(out_lines) - 1
                                        if k + 2 < len(items_section) and re.match(r"^buc$", items_section[k + 2].strip(), re.I):
                                            k += 3
                                        else:
                                            k += 2
                                        continue

                                # --- PRODUCT NAME + next line "code + buc + prices"
                                if line_clean and len(line_clean.split()) >= 1 and k + 1 < len(items_section):
                                    nxt = items_section[k + 1].strip()
                                    m = re.match(
                                        r"^(?:\d+\s+)?(Product Code|Product code|Part No|Part Number)\s*:?\s*([A-Za-z0-9]+)\s+buc\s+(\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)",
                                        nxt
                                    )
                                    if m:
                                        product_name = line_clean
                                        product_code = m.group(2)
                                        qty = m.group(3)
                                        unit_price = m.group(4)
                                        total_price = m.group(5)
                                        skip = 0
                                        if k + 2 < len(items_section) and any(
                                                items_section[k + 2].strip().startswith(x) for x in
                                                ('Cod NC', 'Data', 'Reverse')):
                                            skip = 1
                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency, customer_name, product_name,
                                            product_code, qty, unit_price, total_price
                                        )
                                        last_item_idx = len(out_lines) - 1
                                        k += 2 + skip
                                        continue

                                m_data = re.match(
                                    r"^\d+\s+Data\.?\s+[0-9\-\./]+\s+.+?\s+buc\s+(\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)",
                                    line, re.I
                                )
                                if m_data and k - 1 >= 0:
                                    product_name = items_section[k - 1].strip()
                                    product_code = ''
                                    qty = m_data.group(1)
                                    unit_price = m_data.group(2)
                                    total_price = m_data.group(3)
                                    add_record(
                                        inspect.currentframe().f_lineno,
                                        invoice_no, invoice_date, currency,
                                        customer_name, product_name, product_code,
                                        qty, unit_price, total_price
                                    )
                                    last_item_idx = len(out_lines) - 1
                                    k += 1
                                    continue

                                # --- Discount line: product name in this line, numbers next line
                                if re.search(r"discount", line_clean, re.I) and k + 1 < len(items_section):
                                    nxt = items_section[k + 1].strip()
                                    m_disc_vals = re.match(r"^\d+\s+(\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)", nxt)
                                    if m_disc_vals:
                                        product_name = line_clean
                                        product_code = ''
                                        qty = m_disc_vals.group(1)
                                        unit_price = m_disc_vals.group(2)
                                        total_price = m_disc_vals.group(3)

                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency, customer_name,
                                            product_name, product_code, qty, unit_price, total_price
                                        )
                                        last_item_idx = len(out_lines) - 1

                                        skip_extra = 0
                                        if k + 2 < len(items_section) and re.match(
                                                r"^discount.*buc$", items_section[k + 2].strip(), re.I):
                                            skip_extra = 1
                                        k += 2 + skip_extra
                                        continue

                                # --- Dimension "mm" line -> product name from previous line
                                m_mm = re.match(
                                    r"^\d+\s+[0-9][0-9\-\sxX\.]+mm.*?\s+buc\s+(\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)",
                                    line, re.I
                                )
                                if m_mm and k - 1 >= 0:
                                    product_name = items_section[k - 1].strip()
                                    product_code = ''
                                    qty = m_mm.group(1)
                                    unit_price = m_mm.group(2)
                                    total_price = m_mm.group(3)

                                    add_record(
                                        inspect.currentframe().f_lineno,
                                        invoice_no, invoice_date, currency,
                                        customer_name, product_name, product_code,
                                        qty, unit_price, total_price
                                    )
                                    last_item_idx = len(out_lines) - 1
                                    k += 1
                                    continue

                                # --- General pattern: "<no> <name> buc <qty> <unit> <total>"
                                tm2 = re.match(
                                    r"^\d+\s+([\w%\s\-\/\.:]+)\s+buc\s+(-?\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)",
                                    line
                                )
                                if tm2:
                                    product_name = tm2.group(1).strip()
                                    product_code = ''
                                    qty = tm2.group(2)
                                    unit_price = tm2.group(3)
                                    total_price = tm2.group(4)
                                    add_record(
                                        inspect.currentframe().f_lineno,
                                        invoice_no, invoice_date, currency, customer_name,
                                        product_name, product_code, qty, unit_price, total_price
                                    )
                                    last_item_idx = len(out_lines) - 1
                                    k += 1
                                    continue

                                # --- Pattern without 'buc': "<no> <name> <qty> <unit> <total> [vat]"
                                tm_no_buc = re.match(
                                    r"^\s*\d+\s+(.+?)\s+(-?\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)(?:\s+[\d\-,.]+)?\s*$",
                                    line
                                )

                                if tm_no_buc:
                                    raw_name = tm_no_buc.group(1).strip()
                                    if not re.search(r'[A-Za-zÀ-ÖØ-öø-ÿ]', raw_name):
                                        product_name = None
                                        for j in range(k - 1, -1, -1):
                                            prev = items_section[j].strip()
                                            if prev and not re.match(r"^\d", prev) and "buc" not in prev.lower() and not prev.lower().startswith(("data", "discount")):
                                                product_name = prev
                                                break
                                        if product_name is None:
                                            product_name = raw_name
                                    else:
                                        product_name = raw_name

                                    product_code = ''
                                    qty = tm_no_buc.group(2)
                                    unit_price = tm_no_buc.group(3)
                                    total_price = tm_no_buc.group(4)
                                    add_record(
                                        inspect.currentframe().f_lineno,
                                        invoice_no, invoice_date, currency, customer_name,
                                        product_name, product_code, qty, unit_price, total_price
                                    )
                                    last_item_idx = len(out_lines) - 1
                                    k += 1
                                    continue

                                # --- Code-only line; fill into the last row if code missing
                                code_only_match = re.match(
                                    r"^(?:Product\s+Code|Product\s+code|Product\s*code|Part No|Part Number)\s*:?\s*([A-Za-z0-9]+)(?:\s*buc)?$",
                                    line, flags=re.I
                                )
                                if code_only_match and last_item_idx is not None and last_item_idx >= 0:
                                    splitted = out_lines[last_item_idx].split(",")
                                    if not splitted[5]:
                                        splitted[5] = code_only_match.group(1)
                                        out_lines[last_item_idx] = ",".join(splitted)
                                    k += 1
                                    continue

                                # --- Pass through a marker (kept from original)
                                if line.startswith("DOSYA OKUNAMADI-B"):
                                    out_lines.append(line + f",{pdf_path.name}")
                                    k += 1
                                    continue

                                k += 1

                                # --- Numeric-only price line; use previous lines for product name
                                m_price_numeric = re.match(r"^\d+\s+(\d+)\s+([\d\-,.]+)\s+([\d\-,.]+)", line)
                                if m_price_numeric and k - 1 >= 0:
                                    product_name_line = items_section[k - 2].strip()
                                    if (
                                            product_name_line
                                            and not any(x in product_name_line for x in
                                                        ['buc', 'Data', 'Product Code', 'Product code', 'Part No',
                                                         'Part Number', 'Reverse', 'Discount', 'Total'])
                                            and len(product_name_line.split()) >= 1
                                    ):
                                        product_code = code_line_val
                                        qty = m_price_numeric.group(1)
                                        unit_price = m_price_numeric.group(2)
                                        total_price = m_price_numeric.group(3)
                                        add_record(
                                            inspect.currentframe().f_lineno,
                                            invoice_no, invoice_date, currency, customer_name,
                                            product_name_line, product_code, qty, unit_price, total_price
                                        )
                                        last_item_idx = len(out_lines) - 1
                                        k += 1
                                        continue

                        i += 1

                    if start_idx is None:
                        out_lines.append(f"{invoice_no},{invoice_date},{currency},{customer_name},,,,,")

                if unreadable:
                    out_lines.append(f'FILE NOT READABLE-C,{pdf_path.name}')

    except Exception as e:
        tb = traceback.format_exc()
        out_lines.append(f'FILE NOT READABLE-D,{pdf_path.name},{e!r}')
        print(f"Exception processing {pdf_path.name}: {e!r}")
        print(tb)
        # raise  # Optional: re-raise while developing

    progress = ((idx + 1) / total) * 100 if total else 100
    print(f"[PDF {idx + 1}/{total}] - % {progress:.1f} completed.")

# Write CSV at the end
with open(output_csv, 'w', encoding='utf-8-sig') as f:
    for line in out_lines:
        f.write(line + '\n')

