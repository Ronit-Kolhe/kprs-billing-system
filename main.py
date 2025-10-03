# KPRS Pumps Billing Application
# Version 14.0 - Backup/Restore & Date Handling
# All logic (Database, UI, PDF) is contained within this single file.
# NOTE: This version requires the 'num2words' library. Please install it using: pip install num2words

# --- Core Python Imports ---
import os
import sqlite3
import json
import logging
import traceback
import shutil
from datetime import datetime, timedelta

# --- UI Library (Tkinter) ---
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText
from tkinter import filedialog

# --- PDF Library (ReportLab) ---
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib.enums import TA_RIGHT, TA_LEFT

# --- Helper Library ---
from num2words import num2words

# ===================================================================
# --- SECTION 0: LOGGING & ERROR HANDLING SETUP ---
# ===================================================================

logging.basicConfig(
    filename='app_errors.log', level=logging.ERROR,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

def handle_exception(exc_type, exc_value, exc_traceback):
    """Global exception handler to log errors and show a user-friendly message."""
    error_message = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
    logging.error(f"Unhandled exception:\n{error_message}")
    messagebox.showerror(
        "Unexpected Error",
        "An unexpected error occurred. Please check the 'app_errors.log' file for details."
    )

# ===================================================================
# --- SECTION 1: DATABASE MANAGEMENT LOGIC ---
# ===================================================================

DATABASE_FILE = "billing_database.db"
DB_DATE_FORMAT = "%Y-%m-%d"
DISPLAY_DATE_FORMAT = "%d-%m-%Y"

def db_connect():
    """Establishes a database connection with foreign keys enabled."""
    conn = sqlite3.connect(DATABASE_FILE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def initialize_database():
    """Initializes the database and creates/alters tables if they don't exist."""
    with db_connect() as conn:
        cursor = conn.cursor()
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, address TEXT,
            phone TEXT, gstin TEXT UNIQUE, email TEXT
        );""")
        try: cursor.execute("ALTER TABLE invoices ADD COLUMN gst_rate REAL NOT NULL DEFAULT 18.0;")
        except sqlite3.OperationalError: pass
        try: cursor.execute("ALTER TABLE invoices ADD COLUMN due_date TEXT;")
        except sqlite3.OperationalError: pass
        try: cursor.execute("ALTER TABLE invoices ADD COLUMN status TEXT NOT NULL DEFAULT 'Unpaid';")
        except sqlite3.OperationalError: pass
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER NOT NULL, invoice_date TEXT NOT NULL,
            due_date TEXT, total_amount REAL NOT NULL, gst_rate REAL NOT NULL, status TEXT NOT NULL DEFAULT 'Unpaid',
            items TEXT NOT NULL, FOREIGN KEY (customer_id) REFERENCES customers (id) ON DELETE RESTRICT
        );""")
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS quotations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER NOT NULL, quotation_date TEXT NOT NULL,
            total_amount REAL NOT NULL, gst_rate REAL NOT NULL, status TEXT NOT NULL DEFAULT 'Pending',
            items TEXT NOT NULL, FOREIGN KEY (customer_id) REFERENCES customers (id) ON DELETE RESTRICT
        );""")
        cursor.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);")
        
        initial_settings = {
            'COMPANY_NAME': "KPRS PUMPS PVT. LTD.",
            'COMPANY_ADDRESS': "Gat No. 270, Plot No. 1, Shinde Vasti,\nNear Water Tank, Ravet, Pune - 412101",
            'COMPANY_GSTIN': "27ABCDE1234F1Z5",
            'COMPANY_BANK_DETAILS': "Bank: [Your Bank Name]\nAccount No: [Your Account No]\nIFSC: [Your IFSC Code]",
            'TERMS_AND_CONDITIONS': "1. Goods once sold will not be taken back or exchanged.\n2. Our responsibility ceases immediately after the goods leave our premises.\n3. Interest @18% p.a. will be charged on overdue bills."
        }
        for key, value in initial_settings.items():
            cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))
        conn.commit()
    update_overdue_invoices()

def get_settings():
    with db_connect() as conn:
        return {row['key']: row['value'] for row in conn.execute("SELECT key, value FROM settings")}

def update_settings(settings_dict):
    with db_connect() as conn:
        conn.executemany("UPDATE settings SET value = ? WHERE key = ?", settings_dict.items())
        conn.commit()

def add_customer(name, address, phone, gstin, email):
    try:
        with db_connect() as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO customers (name, address, phone, gstin, email) VALUES (?, ?, ?, ?, ?)", (name, address, phone, gstin, email))
            conn.commit()
            return cursor.lastrowid
    except sqlite3.IntegrityError:
        return None

def get_all_customers():
    with db_connect() as conn:
        return [dict(row) for row in conn.execute("SELECT id, name, gstin FROM customers ORDER BY name ASC")]

def get_customer_details(customer_id):
    with db_connect() as conn:
        customer = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
        return dict(customer) if customer else None

def add_invoice(customer_id, total_amount, gst_rate, items, due_date):
    with db_connect() as conn:
        items_json = json.dumps(items)
        cursor = conn.cursor()
        cursor.execute("INSERT INTO invoices (customer_id, invoice_date, total_amount, gst_rate, items, due_date, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (customer_id, datetime.now().strftime(DB_DATE_FORMAT), total_amount, gst_rate, items_json, due_date, 'Unpaid'))
        conn.commit()
        return cursor.lastrowid

def get_all_invoices():
    with db_connect() as conn:
        query = "SELECT inv.id, inv.invoice_date, inv.total_amount, inv.status, cust.name FROM invoices inv JOIN customers cust ON inv.customer_id = cust.id ORDER BY inv.id DESC"
        return [dict(row) for row in conn.execute(query)]

def get_invoices_by_customer(customer_id):
    with db_connect() as conn:
        query = "SELECT id, invoice_date, total_amount, status FROM invoices WHERE customer_id = ? ORDER BY id DESC"
        return [dict(row) for row in conn.execute(query, (customer_id,))]

def get_invoice_details(invoice_id):
    with db_connect() as conn:
        invoice = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if invoice:
            invoice_dict = dict(invoice)
            invoice_dict['items'] = json.loads(invoice_dict['items'])
            return invoice_dict
        return None

def update_invoice_status(invoice_id, status):
    with db_connect() as conn:
        conn.execute("UPDATE invoices SET status = ? WHERE id = ?", (status, invoice_id))
        conn.commit()

def update_overdue_invoices():
    with db_connect() as conn:
        for inv_id, due_date_str in conn.execute("SELECT id, due_date FROM invoices WHERE status = 'Unpaid'"):
            if due_date_str:
                try:
                    if datetime.now() > datetime.strptime(due_date_str, DISPLAY_DATE_FORMAT):
                        conn.execute("UPDATE invoices SET status = 'Overdue' WHERE id = ?", (inv_id,))
                except ValueError: continue
        conn.commit()

def add_quotation(customer_id, total_amount, gst_rate, items):
    with db_connect() as conn:
        items_json = json.dumps(items)
        cursor = conn.cursor()
        cursor.execute("INSERT INTO quotations (customer_id, quotation_date, total_amount, gst_rate, items, status) VALUES (?, ?, ?, ?, ?, ?)",
                       (customer_id, datetime.now().strftime(DB_DATE_FORMAT), total_amount, gst_rate, items_json, 'Pending'))
        conn.commit()
        return cursor.lastrowid

def get_all_quotations():
    with db_connect() as conn:
        query = "SELECT q.id, q.quotation_date, q.total_amount, q.status, c.name FROM quotations q JOIN customers c ON q.customer_id = c.id ORDER BY q.id DESC"
        return [dict(row) for row in conn.execute(query)]

def get_quotation_details(quotation_id):
    with db_connect() as conn:
        quote = conn.execute("SELECT * FROM quotations WHERE id = ?", (quotation_id,)).fetchone()
        if quote:
            quote_dict = dict(quote)
            quote_dict['items'] = json.loads(quote_dict['items'])
            return quote_dict
        return None

def update_quotation_status(quotation_id, status):
    with db_connect() as conn:
        conn.execute("UPDATE quotations SET status = ? WHERE id = ?", (status, quotation_id))
        conn.commit()

# ===================================================================
# --- SECTION 2: PDF GENERATION LOGIC ---
# ===================================================================
KPRS_ORANGE_PDF = "#F57C00"

def create_shared_pdf(file_path, pdf_data, is_invoice=True):
    doc = SimpleDocTemplate(file_path, pagesize=letter, leftMargin=0.5*inch, rightMargin=0.5*inch, topMargin=0.5*inch, bottomMargin=0.5*inch)
    story = []
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='Normal_RIGHT', parent=styles['Normal'], alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name='Header_LEFT', parent=styles['Normal'], fontSize=10))
    styles.add(ParagraphStyle(name='CustomTitle', parent=styles['h1'], alignment=TA_RIGHT, fontSize=20, leading=22))
    styles.add(ParagraphStyle(name='Details', parent=styles['Normal'], alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name='Footer', parent=styles['Normal'], fontSize=8))
    settings = get_settings()
    company_name = settings.get('COMPANY_NAME', 'KPRS PUMPS PVT. LTD.')
    company_address_html = settings.get('COMPANY_ADDRESS', '').replace('\n', '<br/>')
    company_gstin = settings.get('COMPANY_GSTIN', '')
    company_bank_details_html = settings.get('COMPANY_BANK_DETAILS', '').replace('\n', ' | ')
    terms_html = settings.get('TERMS_AND_CONDITIONS', '').replace('\n', ' ')
    logo = Image("logo.png", width=2*inch, height=0.6*inch) if os.path.exists("logo.png") else Paragraph(company_name, styles['h2'])
    title_text, id_prefix = ("TAX INVOICE", "IN_KPRS") if is_invoice else ("QUOTATION", "QT_KPRS")
    doc_id = pdf_data['invoice_id' if is_invoice else 'quotation_id']
    id_formatted = f"{id_prefix}_{doc_id:04d}"
    date_label, date_value = "Date:", pdf_data['date']
    due_date_label, due_date_value = ("Due Date:", pdf_data.get('due_date', 'N/A')) if is_invoice else ("Validity:", (datetime.strptime(date_value, DISPLAY_DATE_FORMAT) + timedelta(days=7)).strftime(DISPLAY_DATE_FORMAT))
    header_data = [
        [logo, Paragraph(title_text, styles['CustomTitle'])],
        [Paragraph(company_address_html, styles['Header_LEFT']), Paragraph(f"<b>No:</b> {id_formatted}", styles['Details'])],
        [Paragraph(f"<b>GSTIN:</b> {company_gstin}", styles['Header_LEFT']), Paragraph(f"<b>{date_label}</b> {date_value}", styles['Details'])],
        ['', Paragraph(f"<b>{due_date_label}</b> {due_date_value}", styles['Details'])]
    ]
    header_table = Table(header_data, colWidths=[4*inch, 3.5*inch], style=[('VALIGN', (0,0), (-1,-1), 'TOP')])
    story.append(header_table)
    story.append(Spacer(1, 0.2*inch))
    customer = pdf_data['customer']
    formatted_address = customer['address'].replace('\n', '<br/>')
    customer_info = f"<b>Bill To:</b><br/>{customer['name']}<br/>{formatted_address}<br/><b>Phone:</b> {customer['phone']}<br/><b>GSTIN:</b> {customer['gstin']}"
    customer_table = Table([[Paragraph(customer_info, styles['Normal'])]], colWidths=[7.5*inch], style=[('BOX', (0,0), (-1,-1), 1, colors.black), ('PADDING', (0,0), (-1,-1), 10)])
    story.append(customer_table)
    story.append(Spacer(1, 0.3*inch))
    table_header = ["Sr.", "Item Description", "HSN/SAC", "Qty", "Rate (INR)", "Amount (INR)"]
    table_data = [table_header] + [[str(i+1), Paragraph(item['desc'], styles['Normal']), item.get('hsn', ''), item['qty'], f"{item['rate']:.2f}", f"{item['amount']:.2f}"] for i, item in enumerate(pdf_data['items'])]
    item_table = Table(table_data, colWidths=[0.4*inch, 3.5*inch, 0.8*inch, 0.5*inch, 1.1*inch, 1.2*inch], style=[
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor(KPRS_ORANGE_PDF)), ('TEXTCOLOR', (0,0), (-1,0), colors.whitesmoke),
        ('GRID', (0,0), (-1,-1), 1, colors.black), ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('ALIGN', (0,0), (-1,-1), 'CENTER'), ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('ALIGN', (1,1), (1,-1), 'LEFT'), ('PADDING', (0,0), (-1,-1), 5)
    ])
    story.append(item_table)
    grand_total = pdf_data['grand_total']
    rupees_part = int(grand_total)
    paise_part = round((grand_total - rupees_part) * 100)
    rupees_in_words = num2words(rupees_part, lang='en_IN').title()
    amount_in_words = f"Rupees {rupees_in_words}" + (f" and {num2words(paise_part, lang='en_IN').title()} Paise" if paise_part > 0 else "")
    amount_in_words_text = f"<b>Amount in Words:</b><br/>{amount_in_words} Only"
    totals_summary = [
        ['Subtotal:', f"{pdf_data['subtotal']:.2f}"],
        [f"CGST @ {pdf_data['gst_rate']/2:.2f}%:", f"{pdf_data['gst_amount']/2:.2f}"],
        [f"SGST @ {pdf_data['gst_rate']/2:.2f}%:", f"{pdf_data['gst_amount']/2:.2f}"],
        [Paragraph("<b>Grand Total:</b>", styles['Normal']), Paragraph(f"<b>{grand_total:.2f}</b>", styles['Normal'])]
    ]
    totals_table = Table(totals_summary, colWidths=[1.5*inch, 1*inch], style=[
        ('ALIGN', (0,0), (-1,-1), 'RIGHT'), ('GRID', (0,0), (-1,-1), 1, colors.black),
        ('FONTNAME', (0,3), (1,3), 'Helvetica-Bold'), ('BACKGROUND', (0,3), (1,3), colors.lightgrey),
        ('TEXTCOLOR', (0,0), (-1,2), colors.darkgrey), ('VALIGN', (0,0), (-1,-1), 'MIDDLE')
    ])
    summary_table = Table([[Paragraph(amount_in_words_text, styles['Normal']), totals_table]], colWidths=[5*inch, 2.5*inch], style=[('VALIGN', (0,0), (-1,-1), 'TOP')])
    story.append(summary_table)
    story.append(Spacer(1, 0.4*inch))
    signature_text = f"For <b>{company_name}</b><br/><br/><br/><br/>Authorized Signatory"
    footer_data = [[Paragraph(f"<b>Bank Details:</b> {company_bank_details_html}", styles['Footer']), Paragraph(signature_text, styles['Normal_RIGHT'])], [Paragraph(f"<b>Terms & Conditions:</b> {terms_html}", styles['Footer']), '']]
    footer_table = Table(footer_data, colWidths=[5*inch, 2.5*inch], style=[('VALIGN', (0,0), (-1,-1), 'TOP')])
    story.append(footer_table)
    doc.build(story)
    return file_path

# ===================================================================
# --- SECTION 3: GUI APPLICATION LOGIC ---
# ===================================================================
class BillingApp:
    def __init__(self, root):
        self.root = root
        self.root.title("KPRS Pumps - Billing Software")
        self.root.geometry("1280x800")
        
        KPRS_ORANGE, LIGHT_GREY, WHITE, DARK_GREY, FONT_FAMILY = "#F57C00", "#F5F5F5", "#FFFFFF", "#212121", "Segoe UI"
        self.root.configure(bg=LIGHT_GREY)
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure(".", font=(FONT_FAMILY, 10), background=LIGHT_GREY, foreground=DARK_GREY)
        style.configure("TFrame", background=LIGHT_GREY)
        style.configure("TLabel", background=LIGHT_GREY)
        style.configure("TLabelFrame", background=LIGHT_GREY, borderwidth=1, relief="solid")
        style.configure("TLabelFrame.Label", background=LIGHT_GREY, foreground=KPRS_ORANGE, font=(FONT_FAMILY, 12, 'bold'))
        style.configure("TButton", font=(FONT_FAMILY, 10, "bold"), padding=8)
        style.configure("Accent.TButton", font=(FONT_FAMILY, 11, "bold"), background=KPRS_ORANGE, foreground=WHITE)
        style.map("Accent.TButton", background=[("active", "#FF9800"), ("disabled", "#BDBDBD")])
        style.configure("TNotebook", background=LIGHT_GREY, borderwidth=0)
        style.configure("TNotebook.Tab", font=(FONT_FAMILY, 11, 'bold'), padding=[15, 8], foreground=DARK_GREY)
        style.map("TNotebook.Tab", background=[("selected", LIGHT_GREY)], foreground=[("selected", KPRS_ORANGE)])
        style.configure("Treeview", rowheight=25, fieldbackground=WHITE)
        style.configure("Treeview.Heading", font=(FONT_FAMILY, 10, 'bold'), background=KPRS_ORANGE, foreground=WHITE, relief="flat")
        style.map("Treeview.Heading", relief=[('active', 'groove'), ('pressed', 'sunken')])
        
        self.notebook = ttk.Notebook(root, style="TNotebook")
        self.notebook.pack(expand=True, fill='both', padx=20, pady=20)
        
        self.history_tab, self.quotations_tab, self.invoice_tab, self.customers_tab, self.settings_tab = [ttk.Frame(self.notebook, padding=10) for _ in range(5)]
        
        self.notebook.add(self.history_tab, text='Invoice History')
        self.notebook.add(self.quotations_tab, text='Quotations')
        self.notebook.add(self.invoice_tab, text='Create Invoice')
        self.notebook.add(self.customers_tab, text='Manage Customers')
        self.notebook.add(self.settings_tab, text='Settings')
        
        self.create_history_widgets()
        self.create_quotations_widgets()
        self.create_invoice_widgets()
        self.create_customers_widgets()
        self.create_settings_widgets()
        
        self.all_customers_list = []
        self.load_all_data()

    def load_all_data(self):
        self.all_customers_list = get_all_customers()
        self.populate_customer_dropdown(self.customer_dropdown)
        self.load_customers_to_treeview()
        self.load_invoices_to_treeview()
        self.load_quotations_to_treeview()
        self.load_settings_to_form()

    def create_history_widgets(self):
        frame = ttk.LabelFrame(self.history_tab, text="All Invoices", padding=20)
        frame.pack(expand=True, fill='both', padx=10, pady=10)
        cols = ('ID', 'Customer Name', 'Date', 'Total Amount', 'Status')
        self.history_treeview = ttk.Treeview(frame, columns=cols, show='headings')
        self.history_treeview.pack(side='left', fill='both', expand=True)
        for col in cols: self.history_treeview.heading(col, text=col)
        self.history_treeview.column('ID', width=150); self.history_treeview.column('Total Amount', anchor='e', width=150); self.history_treeview.column('Status', anchor='center', width=100)
        self.history_treeview.tag_configure('Paid', background='#d4edda', foreground='#155724')
        self.history_treeview.tag_configure('Unpaid', background='#f8d7da', foreground='#721c24')
        self.history_treeview.tag_configure('Overdue', background='#fff3cd', foreground='#856404')
        self.status_menu = tk.Menu(self.root, tearoff=0)
        self.status_menu.add_command(label="Mark as Paid", command=lambda: self._change_status("Paid"))
        self.status_menu.add_command(label="Mark as Unpaid", command=lambda: self._change_status("Unpaid"))
        self.history_treeview.bind("<Button-3>", lambda e: self._show_context_menu(e, self.history_treeview, self.status_menu))
        ttk.Button(frame, text="View / Reprint PDF", command=self.reprint_selected_invoice, style="Accent.TButton").pack(side='right', fill='y', padx=(20,0), pady=10)

    def create_quotations_widgets(self):
        frame = ttk.LabelFrame(self.quotations_tab, text="All Quotations", padding=20)
        frame.pack(expand=True, fill='both', padx=10, pady=10)
        cols = ('ID', 'Customer Name', 'Date', 'Total Amount', 'Status')
        self.quotations_treeview = ttk.Treeview(frame, columns=cols, show='headings')
        self.quotations_treeview.pack(side='left', fill='both', expand=True)
        for col in cols: self.quotations_treeview.heading(col, text=col)
        self.quotations_treeview.column('ID', width=150); self.quotations_treeview.column('Total Amount', anchor='e', width=150); self.quotations_treeview.column('Status', anchor='center', width=100)
        self.quotations_treeview.tag_configure('Pending', background='#fff3cd', foreground='#856404')
        self.quotations_treeview.tag_configure('Converted', background='#d4edda', foreground='#155724')
        action_frame = ttk.Frame(frame)
        action_frame.pack(side='right', fill='y', padx=(20,0))
        ttk.Button(action_frame, text="Create New Quotation", command=self.open_quotation_creator, style="Accent.TButton").pack(pady=10)
        ttk.Button(action_frame, text="View PDF", command=self.view_selected_quotation).pack(pady=10)
        ttk.Button(action_frame, text="Convert to Invoice", command=self.convert_to_invoice).pack(pady=10)

    def create_settings_widgets(self):
        main_frame = ttk.Frame(self.settings_tab)
        main_frame.pack(expand=True, fill='both', padx=10, pady=10)
        
        info_frame = ttk.LabelFrame(main_frame, text="Company Information", padding=20)
        info_frame.pack(fill='x', pady=(0, 20))
        self.settings_entries = {}
        fields = {
            'COMPANY_NAME': ('Company Name:', 'Entry'), 'COMPANY_GSTIN': ('Company GSTIN:', 'Entry'),
            'COMPANY_ADDRESS': ('Address:', 'Text'), 'COMPANY_BANK_DETAILS': ('Bank Details:', 'Text'),
            'TERMS_AND_CONDITIONS': ('Terms & Conditions:', 'Text')
        }
        for i, (key, (label, widget_type)) in enumerate(fields.items()):
            ttk.Label(info_frame, text=label).grid(row=i, column=0, sticky='nw', padx=10, pady=10)
            widget = ttk.Entry(info_frame, width=80, font=("Segoe UI", 10)) if widget_type == 'Entry' else ScrolledText(info_frame, width=80, height=4, font=("Segoe UI", 10), wrap=tk.WORD, relief=tk.SOLID, borderwidth=1)
            widget.grid(row=i, column=1, sticky='ew', padx=10, pady=10)
            self.settings_entries[key] = widget
        info_frame.grid_columnconfigure(1, weight=1)
        ttk.Button(info_frame, text="Save Settings", command=self.save_settings_from_form, style="Accent.TButton").grid(row=len(fields), column=1, sticky='e', padx=10, pady=20)

        backup_frame = ttk.LabelFrame(main_frame, text="Data Management", padding=20)
        backup_frame.pack(fill='x')
        ttk.Button(backup_frame, text="Backup Database", command=self.backup_database).pack(side='left', padx=10, pady=10)
        ttk.Button(backup_frame, text="Restore Database", command=self.restore_database).pack(side='left', padx=10, pady=10)

    def backup_database(self):
        backup_filename = filedialog.asksaveasfilename(
            initialfile=f"backup_kprs_db_{datetime.now().strftime('%Y-%m-%d')}.db",
            defaultextension=".db",
            filetypes=[("Database Files", "*.db")]
        )
        if backup_filename:
            try:
                shutil.copy(DATABASE_FILE, backup_filename)
                messagebox.showinfo("Success", f"Database backed up successfully to:\n{backup_filename}")
            except Exception as e:
                messagebox.showerror("Backup Failed", f"An error occurred during backup: {e}")

    def restore_database(self):
        if not messagebox.askokcancel("Confirm Restore", "WARNING: This will overwrite all current data with the selected backup. This action cannot be undone. Are you sure you want to continue?"):
            return
        
        restore_filename = filedialog.askopenfilename(
            title="Select a backup file to restore",
            filetypes=[("Database Files", "*.db")]
        )
        if restore_filename:
            try:
                shutil.copy(restore_filename, DATABASE_FILE)
                messagebox.showinfo("Success", "Database restored successfully. The application will now refresh.")
                self.load_all_data() # Refresh all data in the UI
            except Exception as e:
                messagebox.showerror("Restore Failed", f"An error occurred during restore: {e}")

    def load_settings_to_form(self):
        for key, widget in self.settings_entries.items():
            value = get_settings().get(key, "")
            if isinstance(widget, ttk.Entry):
                widget.delete(0, tk.END); widget.insert(0, value)
            else:
                widget.delete('1.0', tk.END); widget.insert('1.0', value)

    def save_settings_from_form(self):
        settings_to_save = {key: widget.get() if isinstance(widget, ttk.Entry) else widget.get('1.0', tk.END).strip() for key, widget in self.settings_entries.items()}
        update_settings(settings_to_save)
        messagebox.showinfo("Success", "Settings have been saved successfully.")

    def _show_context_menu(self, event, treeview, menu):
        if item := treeview.identify_row(event.y):
            treeview.selection_set(item)
            menu.post(event.x_root, event.y_root)

    def _change_status(self, new_status):
        if item := self.history_treeview.focus():
            invoice_id = int(self.history_treeview.item(item)['values'][0].split('_')[-1])
            update_invoice_status(invoice_id, new_status)
            self.load_invoices_to_treeview()

    def load_invoices_to_treeview(self):
        self.history_treeview.delete(*self.history_treeview.get_children())
        for inv in get_all_invoices():
            display_date = datetime.strptime(inv['invoice_date'], DB_DATE_FORMAT).strftime(DISPLAY_DATE_FORMAT)
            self.history_treeview.insert('', 'end', values=(f"IN_KPRS_{inv['id']:04d}", inv['name'], display_date, f"{inv['total_amount']:.2f}", inv['status']), tags=(inv['status'],))

    def load_quotations_to_treeview(self):
        self.quotations_treeview.delete(*self.quotations_treeview.get_children())
        for quote in get_all_quotations():
            display_date = datetime.strptime(quote['quotation_date'], DB_DATE_FORMAT).strftime(DISPLAY_DATE_FORMAT)
            self.quotations_treeview.insert('', 'end', values=(f"QT_KPRS_{quote['id']:04d}", quote['name'], display_date, f"{quote['total_amount']:.2f}", quote['status']), tags=(quote['status'],))

    def reprint_selected_invoice(self):
        if not (item := self.history_treeview.focus()): return messagebox.showwarning("No Selection", "Please select an invoice.")
        self._generate_pdf(int(self.history_treeview.item(item)['values'][0].split('_')[-1]), is_invoice=True)

    def view_selected_quotation(self):
        if not (item := self.quotations_treeview.focus()): return messagebox.showwarning("No Selection", "Please select a quotation.")
        self._generate_pdf(int(self.quotations_treeview.item(item)['values'][0].split('_')[-1]), is_invoice=False)
        
    def _generate_pdf(self, doc_id, is_invoice):
        details = get_invoice_details(doc_id) if is_invoice else get_quotation_details(doc_id)
        if not details: return messagebox.showerror("Error", "Could not retrieve document details.")
        customer = get_customer_details(details['customer_id'])
        subtotal = sum(item['amount'] for item in details['items'])
        gst_rate = details.get('gst_rate', 18.0)
        gst_amount = subtotal * (gst_rate / 100)
        pdf_data = {'customer': customer, 'items': details['items'], 'subtotal': subtotal, 'gst_rate': gst_rate, 'gst_amount': gst_amount, 'grand_total': subtotal + gst_amount}
        date_key = 'invoice_date' if is_invoice else 'quotation_date'
        display_date = datetime.strptime(details[date_key], DB_DATE_FORMAT).strftime(DISPLAY_DATE_FORMAT)
        if is_invoice:
            pdf_data.update({'invoice_id': doc_id, 'date': display_date, 'due_date': details.get('due_date', 'N/A')})
            folder, name = 'invoices', 'Invoice'
        else:
            pdf_data.update({'quotation_id': doc_id, 'date': display_date})
            folder, name = 'quotations', 'Quotation'
        if not os.path.exists(folder): os.makedirs(folder)
        file_path = os.path.join(folder, f"{name}-{'IN' if is_invoice else 'QT'}_KPRS_{doc_id:04d}.pdf")
        try:
            create_shared_pdf(file_path, pdf_data, is_invoice)
            messagebox.showinfo("Success", f"{name} PDF created.")
            os.startfile(os.path.abspath(file_path))
        except Exception:
            handle_exception(*sys.exc_info())

    def create_invoice_widgets(self):
        self.invoice_tab_widgets = self._create_doc_entry_widgets(self.invoice_tab, is_invoice=True, callback=self.generate_invoice)
        self.customer_dropdown = self.invoice_tab_widgets['customer_dropdown']
    
    def _create_doc_entry_widgets(self, parent, is_invoice, callback=None):
        widgets = {}
        customer_frame = ttk.LabelFrame(parent, text="1. Details", padding=20); customer_frame.pack(fill='x', padx=10, pady=10)
        ttk.Label(customer_frame, text="Customer:").grid(row=0, column=0, padx=10, pady=10, sticky='w')
        widgets['customer_var'] = tk.StringVar()
        widgets['customer_dropdown'] = ttk.Combobox(customer_frame, textvariable=widgets['customer_var'], width=50, font=("Segoe UI", 10))
        widgets['customer_dropdown'].grid(row=0, column=1, padx=10, pady=10, sticky='w')
        if is_invoice:
             ttk.Label(customer_frame, text="Due Date:").grid(row=0, column=2, padx=20, pady=10, sticky='w')
             widgets['due_date_var'] = tk.StringVar(value=(datetime.now() + timedelta(days=15)).strftime(DISPLAY_DATE_FORMAT))
             ttk.Entry(customer_frame, textvariable=widgets['due_date_var'], width=15).grid(row=0, column=3, padx=10, pady=10, sticky='w')
        widgets['customer_details_label'] = ttk.Label(customer_frame, text="Select a customer.", foreground="#F57C00", font=("Segoe UI", 9))
        widgets['customer_details_label'].grid(row=1, column=0, columnspan=4, sticky='w', padx=10, pady=5)
        item_frame = ttk.LabelFrame(parent, text="2. Add Items", padding=20); item_frame.pack(fill='x', padx=10, pady=10)
        fields = {"Description:": 50, "HSN/SAC:": 15, "Quantity:": 10, "Rate (INR):": 15}
        widgets['item_entries'] = {}
        for i, (text, width) in enumerate(fields.items()):
            ttk.Label(item_frame, text=text).grid(row=0, column=i, sticky='w', padx=5)
            widgets['item_entries'][text] = ttk.Entry(item_frame, width=width, font=("Segoe UI", 10))
            widgets['item_entries'][text].grid(row=1, column=i, padx=5, pady=5)
        ttk.Button(item_frame, text="Add Item", command=lambda: self.add_item_to_doc(widgets)).grid(row=1, column=len(fields), padx=20, pady=5, sticky='e')
        item_frame.grid_columnconfigure(0, weight=1)
        bottom_frame = ttk.Frame(parent); bottom_frame.pack(expand=True, fill='both', padx=10, pady=10)
        items_display_frame = ttk.LabelFrame(bottom_frame, text="Items", padding=20); items_display_frame.pack(side=tk.LEFT, expand=True, fill='both')
        cols = ('#', 'Description', 'HSN', 'Qty', 'Rate', 'Amount')
        widgets['items_treeview'] = ttk.Treeview(items_display_frame, columns=cols, show='headings'); widgets['items_treeview'].pack(fill='both', expand=True)
        for col in cols: widgets['items_treeview'].heading(col, text=col)
        widgets['items_treeview'].column('#', width=40); widgets['items_treeview'].column('HSN', width=80); widgets['items_treeview'].column('Qty', width=50); widgets['items_treeview'].column('Rate', width=100, anchor='e'); widgets['items_treeview'].column('Amount', width=100, anchor='e')
        totals_frame = ttk.LabelFrame(bottom_frame, text="Final Totals", padding=20); totals_frame.pack(side=tk.RIGHT, fill='y', padx=(20,0))
        widgets['subtotal_label'] = ttk.Label(totals_frame, text="Subtotal: 0.00", font=("Segoe UI", 11)); widgets['subtotal_label'].pack(pady=10, anchor='w')
        gst_frame = ttk.Frame(totals_frame); gst_frame.pack(fill='x', pady=10)
        ttk.Label(gst_frame, text="GST @").pack(side='left')
        widgets['gst_rate_var'] = tk.StringVar(value="18.0")
        ttk.Entry(gst_frame, textvariable=widgets['gst_rate_var'], width=5, font=("Segoe UI", 10)).pack(side='left', padx=(5,2))
        ttk.Label(gst_frame, text="%:").pack(side='left')
        widgets['gst_label'] = ttk.Label(gst_frame, text="0.00", font=("Segoe UI", 11)); widgets['gst_label'].pack(side='right')
        widgets['total_label'] = ttk.Label(totals_frame, text="Total: 0.00", font=("Segoe UI", 16, 'bold'), foreground="#F57C00"); widgets['total_label'].pack(pady=15, anchor='w')
        ttk.Button(totals_frame, text=f"Generate & Save {'Invoice' if is_invoice else 'Quotation'}", command=callback, style="Accent.TButton").pack(pady=20, ipady=10, fill='x')
        ttk.Button(totals_frame, text="Clear All", command=lambda: self.clear_doc_form(widgets, is_invoice)).pack(pady=5, fill='x')
        widgets['items'] = []; widgets['current_customer_id'] = None
        widgets['gst_rate_var'].trace_add("write", lambda *args: self.update_totals(widgets))
        widgets['customer_dropdown'].bind("<<ComboboxSelected>>", lambda e: self.on_customer_select(widgets))
        widgets['customer_dropdown'].bind("<KeyRelease>", lambda e: self.filter_customers(e, widgets['customer_var'], widgets['customer_dropdown']))
        return widgets

    def add_item_to_doc(self, widgets):
        try:
            desc = widgets['item_entries']["Description:"].get()
            qty = int(widgets['item_entries']["Quantity:"].get())
            rate = float(widgets['item_entries']["Rate (INR):"].get())
            if not desc or qty <= 0 or rate < 0: raise ValueError("Invalid item details provided.")
        except ValueError:
            return messagebox.showerror("Invalid Input", "Please enter valid item details (Description not empty, Quantity/Rate are positive numbers).")
        hsn = widgets['item_entries']["HSN/SAC:"].get()
        item = {'desc': desc, 'hsn': hsn, 'qty': qty, 'rate': rate, 'amount': qty * rate}
        widgets['items'].append(item)
        widgets['items_treeview'].insert('', 'end', values=(len(widgets['items']), desc, hsn, qty, f"{rate:.2f}", f"{item['amount']:.2f}"))
        for entry in widgets['item_entries'].values(): entry.delete(0, 'end')
        widgets['item_entries']["Description:"].focus()
        self.update_totals(widgets)

    def update_totals(self, widgets):
        subtotal = sum(item['amount'] for item in widgets['items'])
        try: gst_rate = float(widgets['gst_rate_var'].get())
        except (ValueError, tk.TclError): gst_rate = 0.0
        gst_amount = subtotal * (gst_rate / 100)
        grand_total = subtotal + gst_amount
        widgets['subtotal_label'].config(text=f"Subtotal: {subtotal:.2f}")
        widgets['gst_label'].config(text=f"{gst_amount:.2f}")
        widgets['total_label'].config(text=f"Total: {grand_total:.2f}")

    def generate_invoice(self):
        self._generate_document(self.invoice_tab_widgets, is_invoice=True)

    def _generate_document(self, widgets, is_invoice, window_to_close=None):
        if not widgets['current_customer_id'] or not widgets['items']: return messagebox.showerror("Error", "Please select a customer and add items.")
        try:
            gst_rate = float(widgets['gst_rate_var'].get())
            if gst_rate < 0: raise ValueError
        except ValueError: return messagebox.showerror("Invalid Input", "Please enter a valid, non-negative GST rate.")
        subtotal = sum(item['amount'] for item in widgets['items'])
        grand_total = subtotal * (1 + gst_rate / 100)
        if is_invoice:
            due_date = widgets['due_date_var'].get()
            if not due_date: return messagebox.showerror("Error", "Please enter a Due Date.")
            doc_id = add_invoice(widgets['current_customer_id'], grand_total, gst_rate, widgets['items'], due_date)
        else:
            doc_id = add_quotation(widgets['current_customer_id'], grand_total, gst_rate, widgets['items'])
        if not doc_id: return messagebox.showerror("Database Error", "Failed to save document.")
        self.clear_doc_form(widgets, is_invoice)
        if window_to_close: window_to_close.destroy()
        self._generate_pdf(doc_id, is_invoice)
        if is_invoice: self.load_invoices_to_treeview()
        else: self.load_quotations_to_treeview()

    def populate_customer_dropdown(self, dropdown):
        display_list = [f"{c['name']} - {c['gstin']}" for c in self.all_customers_list]
        dropdown['values'] = display_list
        self.customer_map = {f"{c['name']} - {c['gstin']}": c['id'] for c in self.all_customers_list}

    def on_customer_select(self, widgets):
        if (selection := widgets['customer_var'].get()) in self.customer_map:
            widgets['current_customer_id'] = self.customer_map[selection]
            if details := get_customer_details(widgets['current_customer_id']):
                widgets['customer_details_label'].config(text=f"Name: {details['name']}\nAddress: {details['address']}")
        else:
            widgets['current_customer_id'] = None
            if widgets['customer_details_label'].winfo_exists():
                widgets['customer_details_label'].config(text="Select a customer.")

    def filter_customers(self, event, var, dropdown):
        if event.keysym in ("Up", "Down", "Return", "Escape"): return
        search_term = var.get().lower()
        display_list = [f"{c['name']} - {c['gstin']}" for c in self.all_customers_list]
        dropdown['values'] = [c for c in display_list if search_term in c.lower()] if search_term else display_list
            
    def clear_doc_form(self, widgets, is_invoice):
        widgets['customer_var'].set('')
        self.on_customer_select(widgets)
        for entry in widgets['item_entries'].values(): entry.delete(0, 'end')
        widgets['items_treeview'].delete(*widgets['items_treeview'].get_children())
        widgets['items'].clear()
        widgets['gst_rate_var'].set("18.0")
        if is_invoice: widgets['due_date_var'].set((datetime.now() + timedelta(days=15)).strftime(DISPLAY_DATE_FORMAT))
        self.update_totals(widgets)

    def create_customers_widgets(self):
        main_pane = ttk.PanedWindow(self.customers_tab, orient=tk.HORIZONTAL)
        main_pane.pack(expand=True, fill='both', padx=10, pady=10)
        list_frame = ttk.LabelFrame(main_pane, text="Existing Customers", padding=20)
        main_pane.add(list_frame, weight=1)
        cols = ('ID', 'Name', 'GSTIN')
        self.customer_treeview = ttk.Treeview(list_frame, columns=cols, show='headings')
        self.customer_treeview.pack(fill='both', expand=True)
        for col in cols: self.customer_treeview.heading(col, text=col)
        self.customer_treeview.column('ID', width=50); self.customer_treeview.column('Name', width=200)
        self.customer_treeview.bind("<<TreeviewSelect>>", self.on_customer_history_select)
        right_pane = ttk.Frame(main_pane); main_pane.add(right_pane, weight=2)
        add_customer_frame = ttk.LabelFrame(right_pane, text="Add/Update Customer", padding=20)
        add_customer_frame.pack(fill='x', pady=(0, 10))
        self.customer_entries = {}
        for i, field in enumerate(["Name:", "Address:", "Phone:", "GSTIN:", "Email:"]):
            ttk.Label(add_customer_frame, text=field).grid(row=i, column=0, sticky='w', padx=10, pady=5)
            self.customer_entries[field] = ttk.Entry(add_customer_frame, width=60, font=("Segoe UI", 10))
            self.customer_entries[field].grid(row=i, column=1, sticky='ew', padx=10, pady=5)
        add_customer_frame.grid_columnconfigure(1, weight=1)
        ttk.Button(add_customer_frame, text="Save Customer", command=self.save_new_customer, style="Accent.TButton").grid(row=5, column=1, sticky='e', padx=10, pady=15)
        self.history_frame_label = ttk.LabelFrame(right_pane, text="Invoice History for: ", padding=20)
        self.history_frame_label.pack(expand=True, fill='both')
        history_cols = ('ID', 'Date', 'Total', 'Status')
        self.customer_history_treeview = ttk.Treeview(self.history_frame_label, columns=history_cols, show='headings')
        self.customer_history_treeview.pack(fill='both', expand=True)
        for col in history_cols: self.customer_history_treeview.heading(col, text=col)
        self.customer_history_treeview.column('ID', width=100); self.customer_history_treeview.column('Total', anchor='e'); self.customer_history_treeview.column('Status', anchor='center')

    def on_customer_history_select(self, event):
        if not (item := self.customer_treeview.focus()): return
        values = self.customer_treeview.item(item)['values']
        customer_id, customer_name = values[0], values[1]
        self.history_frame_label.config(text=f"Invoice History for: {customer_name}")
        self.customer_history_treeview.delete(*self.customer_history_treeview.get_children())
        for inv in get_invoices_by_customer(customer_id):
            display_date = datetime.strptime(inv['invoice_date'], DB_DATE_FORMAT).strftime(DISPLAY_DATE_FORMAT)
            self.customer_history_treeview.insert('', 'end', values=(f"IN_KPRS_{inv['id']:04d}", display_date, f"{inv['total_amount']:.2f}", inv['status']))

    def save_new_customer(self):
        name = self.customer_entries["Name:"].get(); gstin = self.customer_entries["GSTIN:"].get()
        if not name or not gstin: return messagebox.showerror("Validation Error", "Customer Name and GSTIN are required.")
        if add_customer(name, self.customer_entries["Address:"].get(), self.customer_entries["Phone:"].get(), gstin, self.customer_entries["Email:"].get()):
            messagebox.showinfo("Success", f"Customer '{name}' added.")
            for entry in self.customer_entries.values(): entry.delete(0, 'end')
            self.load_all_data()
        else:
            messagebox.showerror("Error", f"A customer with GSTIN '{gstin}' already exists.")

    def load_customers_to_treeview(self):
        self.customer_treeview.delete(*self.customer_treeview.get_children())
        for cust in self.all_customers_list:
            if details := get_customer_details(cust['id']):
                self.customer_treeview.insert('', 'end', values=(details['id'], details['name'], details['gstin']))

    def open_quotation_creator(self):
        window = tk.Toplevel(self.root)
        window.title("Create New Quotation")
        window.geometry("1100x700")
        callback = lambda: self._generate_document(widgets, is_invoice=False, window_to_close=window)
        widgets = self._create_doc_entry_widgets(window, is_invoice=False, callback=callback)
        self.populate_customer_dropdown(widgets['customer_dropdown'])

    def convert_to_invoice(self):
        if not (item := self.quotations_treeview.focus()): return messagebox.showwarning("No Selection", "Please select a quotation to convert.")
        values = self.quotations_treeview.item(item)['values']
        if values[4] == 'Converted': return messagebox.showinfo("Already Converted", "This quotation has already been converted.")
        quote_id = int(values[0].split('_')[-1])
        quote_details = get_quotation_details(quote_id)
        if not quote_details: return messagebox.showerror("Error", "Could not fetch quotation details.")
        self.clear_doc_form(self.invoice_tab_widgets, is_invoice=True)
        customer = get_customer_details(quote_details['customer_id'])
        self.invoice_tab_widgets['customer_var'].set(f"{customer['name']} - {customer['gstin']}")
        self.on_customer_select(self.invoice_tab_widgets)
        self.invoice_tab_widgets['gst_rate_var'].set(str(quote_details['gst_rate']))
        for item_data in quote_details['items']:
            widgets = self.invoice_tab_widgets
            widgets['items'].append(item_data)
            widgets['items_treeview'].insert('', 'end', values=(len(widgets['items']), item_data['desc'], item_data['hsn'], item_data['qty'], f"{item_data['rate']:.2f}", f"{item_data['amount']:.2f}"))
        self.update_totals(self.invoice_tab_widgets)
        update_quotation_status(quote_id, 'Converted')
        self.load_quotations_to_treeview()
        self.notebook.select(self.invoice_tab)
        messagebox.showinfo("Success", "Quotation details have been loaded. Please verify and generate the invoice.")

# ===================================================================
# --- APPLICATION ENTRY POINT ---
# ===================================================================
if __name__ == "__main__":
    initialize_database()
    root = tk.Tk()
    # Set the global exception handler
    root.tk.call('namespace', 'eval', 'tcl_patch_94863', '''
        proc bgerror {err} {
            # This can be customized to show a dialog or log differently
            puts "Background error: $err"
        }
    ''')
    root.report_callback_exception = handle_exception
    app = BillingApp(root)
    root.mainloop()


