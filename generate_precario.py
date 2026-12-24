def main():
    if not os.path.exists(INPUT_CSV):
        print(f"Error: '{INPUT_CSV}' not found.")
        return

    if not os.path.exists(TEMPLATE_PDF):
        print(f"Error: '{TEMPLATE_PDF}' not found.")
        return

    items = parse_products(INPUT_CSV)
    if not items:
        print(f"No valid products found in '{INPUT_CSV}'.")
        return

    writer = PdfWriter()
    total_pages = math.ceil(len(items) / TAGS_PER_PAGE)

    for page_num in range(total_pages):
        template_reader = PdfReader(TEMPLATE_PDF)
        template_page = template_reader.pages[0]
        page_width = float(template_page.mediabox.width)
        page_height = float(template_page.mediabox.height)

        chunk = items[page_num * TAGS_PER_PAGE : (page_num + 1) * TAGS_PER_PAGE]
        overlay = build_overlay_page(chunk, page_width, page_height)

        added_page = writer.add_page(template_page)
        added_page.merge_page(overlay.pages[0])

    with open(OUTPUT_PDF, "wb") as out_file:
        writer.write(out_file)

    print(f"Generated '{OUTPUT_PDF}' with {len(items)} product(s) across {total_pages} page(s).")


if __name__ == "__main__":
    main()
