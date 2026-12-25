import io
import math
import os
import sys
import textwrap
import threading
from decimal import Decimal, ROUND_DOWN
import tkinter as tk
from tkinter import messagebox, ttk

import requests
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas


# --- Paths & PDF Layout Constants ---
def get_app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_template_path(filename: str) -> str:
    local_path = os.path.join(get_app_dir(), filename)
    if os.path.exists(local_path):
        return local_path
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        bundled_path = os.path.join(sys._MEIPASS, filename)
        if os.path.exists(bundled_path):
            return bundled_path
    return local_path


APP_DIR = get_app_dir()
TOKEN_FILE = os.path.join(APP_DIR, "token.txt")
TEMPLATE_PDF = get_template_path("precario_template.pdf")
OUTPUT_PDF = os.path.join(APP_DIR, "precario_preenchido.pdf")

DEFAULT_STORE = "1595"

COLS = 3
ROWS = 8
TAGS_PER_PAGE = COLS * ROWS
COL_STEP = 184.25
ROW_STEP = 102.047

DE_X, DE_Y = 70.0, 766.0
POR_X, POR_Y = 141.0, 763.0
DESC_X, DESC_Y = 105.5, 815.0
DESC_FONT_SIZE = 7.5
DESC_LINE_GAP = 9.0
DESC_MAX_CHARS = 32


# --- API Logic ---
def build_headers(token: str) -> dict:
    clean_token = token.strip()
    if clean_token.lower().startswith("bearer "):
        clean_token = clean_token[7:].strip()
    return {
        "Accept": "application/json",
        "Content-Type": "application/json;charset=UTF-8",
        "Authorization": f"Bearer {clean_token}",
        "Origin": "http://fsj-prodvenc-react.private.prd.azure.farmaciassaojoao.com.br",
        "Referer": "http://fsj-prodvenc-react.private.prd.azure.farmaciassaojoao.com.br/",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
    }


def fetch_product_and_discount(ean: str, token: str, store_id: str) -> dict:
    headers = build_headers(token)

    # 1. Get ID, description, and original price from the first API
    url_prod = (
        f"http://fsj-prodvencs-api.private.prd.azure.farmaciassaojoao.com.br"
        f"/api/produtos?produtoid={ean}"
    )
    r1 = requests.get(url_prod, headers=headers, timeout=15)
    r1.raise_for_status()
    raw = r1.json()
    data = raw if isinstance(raw, list) else (raw.get("data") or [])

    prod_item = None
    for item in data:
        pid = item.get("id")
        if pid is not None and str(pid) != "-1":
            prod_item = item
            break

    if not prod_item:
        raise ValueError(f"EAN {ean} não encontrado na API de produtos.")

    product_id = str(prod_item["id"])
    descricao = str(
        prod_item.get("description")
        or prod_item.get("descricao")
        or prod_item.get("name")
        or prod_item.get("nome")
        or ""
    ).strip()

    raw_price = prod_item.get("value") if prod_item.get("value") is not None else prod_item.get("valor")
    if raw_price is None:
        raise ValueError(f"Produto {product_id} não retornou valor na API de produtos.")
    original = Decimal(str(raw_price))

    # 2. Get only the discount percentage from the second API
    url_desc = (
        f"http://fsj-gerenciamento-prodvencs-api.k3s.prd.farmaciassaojoao.com.br"
        f"/api/v1/management/prodvencs?stores={store_id}&products={product_id}&active=true&page=0"
    )
    r2 = requests.get(url_desc, headers=headers, timeout=15)
    r2.raise_for_status()
    content = r2.json().get("content") or []

    if not content:
        raise ValueError(f"Produto {product_id} sem cadastro ativo em ProdVenc (loja {store_id}).")

    chosen = next((c for c in content if (c.get("discount") or 0) > 0), content[0])
    discount = Decimal(str(chosen.get("discount") or 0))

    raw_discounted = original * (Decimal("1") - (discount / Decimal("100")))
    discounted = raw_discounted.quantize(Decimal("0.01"), rounding=ROUND_DOWN)

    return {
        "product_id": product_id,
        "descricao": descricao,
        "original": f"{original:.2f}".replace(".", ","),
        "discounted": f"{discounted:.2f}".replace(".", ","),
        "discount_pct": f"{discount:g}%",
    }


# --- PDF Generation ---
def build_overlay_page(page_items: list[dict], page_width: float, page_height: float) -> PdfReader:
    packet = io.BytesIO()
    c = canvas.Canvas(packet, pagesize=(page_width, page_height))

    for idx, item in enumerate(page_items):
        row = idx // COLS
        col = idx % COLS

        descricao = item["descricao"]
        if descricao:
            lines = textwrap.wrap(descricao, width=DESC_MAX_CHARS)[:2]
            c.setFont("Helvetica-Bold", DESC_FONT_SIZE)
            base_x = DESC_X + col * COL_STEP
            base_y = DESC_Y - row * ROW_STEP
            for line_idx, line in enumerate(lines):
                c.drawCentredString(base_x, base_y - line_idx * DESC_LINE_GAP, line)

        c.setFont("Helvetica", 13)
        c.drawCentredString(DE_X + col * COL_STEP, DE_Y - row * ROW_STEP, item["original"])

        c.setFont("Helvetica-Bold", 18)
        c.drawCentredString(POR_X + col * COL_STEP, POR_Y - row * ROW_STEP, item["discounted"])

    c.save()
    packet.seek(0)
    return PdfReader(packet)


def generate_pdf(items: list[dict]) -> int:
    if not os.path.exists(TEMPLATE_PDF):
        raise FileNotFoundError(f"Template não encontrado: {TEMPLATE_PDF}")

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

    return total_pages


# --- GUI ---
class PrecarioApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Gerador de Preçário - ProdVenc")
        self.geometry("800x520")
        self.minsize(700, 440)

        self.products: list[dict] = []
        self._build_ui()
        self._load_saved_token()

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}

        # Top frame: Token & Store
        top = ttk.LabelFrame(self, text="Configuração")
        top.pack(fill="x", **pad)

        ttk.Label(top, text="Token:").grid(row=0, column=0, sticky="w", padx=6, pady=6)
        self.token_var = tk.StringVar()
        self.token_entry = ttk.Entry(top, textvariable=self.token_var, show="*")
        self.token_entry.grid(row=0, column=1, sticky="ew", padx=6, pady=6)

        ttk.Label(top, text="Loja:").grid(row=0, column=2, sticky="w", padx=6, pady=6)
        self.store_var = tk.StringVar(value=DEFAULT_STORE)
        ttk.Entry(top, textvariable=self.store_var, width=8).grid(row=0, column=3, padx=6, pady=6)

        ttk.Button(top, text="Salvar Token", command=self._save_token).grid(row=0, column=4, padx=6, pady=6)
        top.columnconfigure(1, weight=1)

        # Input frame: EAN & Quantity
        ean_frame = ttk.Frame(self)
        ean_frame.pack(fill="x", **pad)

        ttk.Label(ean_frame, text="EAN / Código:").pack(side="left", padx=(0, 6))
        self.ean_var = tk.StringVar()
        self.ean_entry = ttk.Entry(ean_frame, textvariable=self.ean_var, font=("Segoe UI", 11))
        self.ean_entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.ean_entry.bind("<Return>", lambda _e: self._on_add_click())

        ttk.Label(ean_frame, text="Qtd:").pack(side="left", padx=(0, 4))
        self.qty_var = tk.StringVar(value="1")
        self.qty_spin = ttk.Spinbox(
            ean_frame, from_=1, to=99, textvariable=self.qty_var, width=5, font=("Segoe UI", 11)
        )
        self.qty_spin.pack(side="left", padx=(0, 8))
        self.qty_spin.bind("<Return>", lambda _e: self._on_add_click())

        self.add_btn = ttk.Button(ean_frame, text="Adicionar", command=self._on_add_click)
        self.add_btn.pack(side="left")

        # Table frame
        table_frame = ttk.Frame(self)
        table_frame.pack(fill="both", expand=True, **pad)

        cols = ("id", "descricao", "original", "discounted", "discount", "qty")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="extended")
        self.tree.heading("id", text="ID")
        self.tree.heading("descricao", text="Descrição")
        self.tree.heading("original", text="De (R$)")
        self.tree.heading("discounted", text="Por (R$)")
        self.tree.heading("discount", text="Desc.")
        self.tree.heading("qty", text="Qtd")

        self.tree.column("id", width=85, anchor="center")
        self.tree.column("descricao", width=350, anchor="w")
        self.tree.column("original", width=80, anchor="center")
        self.tree.column("discounted", width=80, anchor="center")
        self.tree.column("discount", width=60, anchor="center")
        self.tree.column("qty", width=50, anchor="center")

        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Action buttons
        actions = ttk.Frame(self)
        actions.pack(fill="x", **pad)

        ttk.Button(actions, text="Remover Selecionado", command=self._remove_selected).pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="Limpar Lista", command=self._clear_all).pack(side="left")

        self.pdf_btn = ttk.Button(actions, text="Gerar PDF", command=self._on_generate_pdf)
        self.pdf_btn.pack(side="right")

        # Status bar
        self.status_var = tk.StringVar(value="Pronto. Bipe ou digite um EAN e pressione Enter.")
        ttk.Label(self, textvariable=self.status_var, relief="sunken", anchor="w").pack(fill="x", side="bottom")

        self.ean_entry.focus_set()

    def _total_tags(self) -> int:
        return sum(item["qty"] for item in self.products)

    def _load_saved_token(self):
        if os.path.exists(TOKEN_FILE):
            try:
                with open(TOKEN_FILE, "r", encoding="utf-8") as f:
                    self.token_var.set(f.read().strip())
            except OSError:
                pass

    def _save_token(self):
        token = self.token_var.get().strip()
        if not token:
            return
        try:
            with open(TOKEN_FILE, "w", encoding="utf-8") as f:
                f.write(token)
            self.status_var.set("Token salvo em token.txt.")
        except OSError as exc:
            messagebox.showerror("Erro", f"Não foi possível salvar token.txt:\n{exc}")

    def _on_add_click(self):
        ean = self.ean_var.get().strip()
        token = self.token_var.get().strip()
        store = self.store_var.get().strip() or DEFAULT_STORE

        if not token:
            messagebox.showwarning("Token vazio", "Cole o Bearer token antes de consultar.")
            return
        if not ean:
            return

        try:
            qty = int(self.qty_var.get().strip())
            if qty < 1:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Quantidade inválida", "Informe uma quantidade inteira maior ou igual a 1.")
            self.qty_var.set("1")
            return

        self.add_btn.config(state="disabled")
        self.ean_entry.config(state="disabled")
        self.qty_spin.config(state="disabled")
        self.status_var.set(f"Consultando EAN {ean}...")

        threading.Thread(
            target=self._fetch_worker, args=(ean, token, store, qty), daemon=True
        ).start()

    def _fetch_worker(self, ean: str, token: str, store: str, qty: int):
        try:
            item = fetch_product_and_discount(ean, token, store)
            item["qty"] = qty
            self.after(0, self._on_fetch_success, item)
        except requests.HTTPError as exc:
            code = exc.response.status_code if exc.response is not None else "?"
            msg = f"Erro HTTP {code} ao consultar {ean}. Verifique se o token ainda é válido."
            self.after(0, self._on_fetch_error, msg)
        except Exception as exc:
            self.after(0, self._on_fetch_error, str(exc))

    def _on_fetch_success(self, item: dict):
        self.products.append(item)
        self.tree.insert(
            "",
            "end",
            values=(
                item["product_id"],
                item["descricao"],
                item["original"],
                item["discounted"],
                item["discount_pct"],
                item["qty"],
            ),
        )
        self.ean_var.set("")
        self.qty_var.set("1")
        self.status_var.set(
            f"Adicionado: {item['qty']}x {item['descricao']} ({item['original']} -> {item['discounted']}) "
            f"| Total: {len(self.products)} produto(s) / {self._total_tags()} etiqueta(s)"
        )
        self._unlock_input()

    def _on_fetch_error(self, msg: str):
        self.status_var.set(f"Falha: {msg}")
        messagebox.showerror("Erro na consulta", msg)
        self._unlock_input()

    def _unlock_input(self):
        self.add_btn.config(state="normal")
        self.ean_entry.config(state="normal")
        self.qty_spin.config(state="normal")
        self.ean_entry.focus_set()
        self.ean_entry.select_range(0, "end")

    def _remove_selected(self):
        selected = self.tree.selection()
        if not selected:
            return
        indices = sorted((self.tree.index(item_id) for item_id in selected), reverse=True)
        for item_id in selected:
            self.tree.delete(item_id)
        for idx in indices:
            del self.products[idx]
        self.status_var.set(
            f"Removido(s) {len(indices)} item(ns). "
            f"Total: {len(self.products)} produto(s) / {self._total_tags()} etiqueta(s)"
        )

    def _clear_all(self):
        self.tree.delete(*self.tree.get_children())
        self.products.clear()
        self.status_var.set("Lista limpa.")

    def _on_generate_pdf(self):
        if not self.products:
            messagebox.showwarning("Lista vazia", "Adicione pelo menos um produto antes de gerar o PDF.")
            return

        expanded_items = [item for item in self.products for _ in range(item["qty"])]

        try:
            pages = generate_pdf(expanded_items)
            self.status_var.set(
                f"PDF gerado com {len(expanded_items)} etiqueta(s) em {pages} página(s)."
            )
            messagebox.showinfo("Sucesso", f"Arquivo salvo em:\n{OUTPUT_PDF}")
        except Exception as exc:
            messagebox.showerror("Erro ao gerar PDF", str(exc))


if __name__ == "__main__":
    app = PrecarioApp()
    app.mainloop()
