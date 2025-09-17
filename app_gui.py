import os
import sys
import threading
import subprocess
import queue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from teams_chat_scraper import TeamsCollector

# --- Wrapper ca să dăm selecția din GUI (fără input()) -----------------------
class GUITeamsCollector(TeamsCollector):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.gui_selected_indices = None

    def display_chat_selection(self, chat_names):
        return self.gui_selected_indices if self.gui_selected_indices is not None else super().display_chat_selection(chat_names)

# --- Logger thread-safe în Text ----------------------------------------------
class TkTextHandler:
    def __init__(self, text_widget: tk.Text):
        self.text = text_widget
        self.queue = queue.Queue()
        self._schedule_poll()

    def write(self, msg: str):
        self.queue.put(msg)

    def flush(self):  # pentru compatibilitate cu stream handler
        pass

    def _schedule_poll(self):
        try:
            while True:
                msg = self.queue.get_nowait()
                self.text.insert(tk.END, msg)
                self.text.see(tk.END)
        except queue.Empty:
            pass
        self.text.after(100, self._schedule_poll)

# --- GUI principal ------------------------------------------------------------
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("MS Teams Chat Exporter - GUI")
        self.geometry("1000x650")

        # state
        self.scraper: GUITeamsCollector | None = None
        self.chat_items = []
        self.chat_names = []
        self._viz_thread = None  # server Flask rulat în thread

        # notebook
        self.nb = ttk.Notebook(self)
        self.frm_ctrl = ttk.Frame(self.nb)
        self.frm_log = ttk.Frame(self.nb)
        self.nb.add(self.frm_ctrl, text="Control")
        self.nb.add(self.frm_log, text="Log / Status")
        self.nb.pack(fill=tk.BOTH, expand=True)

        self._build_control_tab()
        self._build_log_tab()

        # redirecționează stdout/stderr în zona de log
        sys.stdout = TkTextHandler(self.txt_log)
        sys.stderr = TkTextHandler(self.txt_log)

        # închidere curată
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # -- UI --------------------------------------------------------------------
    def _build_control_tab(self):
        left = ttk.Frame(self.frm_ctrl, padding=10)
        left.pack(side=tk.LEFT, fill=tk.Y)

        # Output dir
        default_out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "teams_complete_export")
        self.var_outdir = tk.StringVar(value=default_out)
        ttk.Label(left, text="Output directory").pack(anchor="w")
        row = ttk.Frame(left); row.pack(fill=tk.X, pady=2)
        self.ent_outdir = ttk.Entry(row, textvariable=self.var_outdir, width=45)
        self.ent_outdir.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(row, text="Browse...", command=self._choose_outdir).pack(side=tk.LEFT, padx=5)

        # opțiuni
        self.var_headless = tk.BooleanVar(value=False)
        self.var_images = tk.BooleanVar(value=True)
        self.var_incognito = tk.BooleanVar(value=False)
        ttk.Checkbutton(left, text="Headless", variable=self.var_headless).pack(anchor="w", pady=2)
        ttk.Checkbutton(left, text="Download images", variable=self.var_images).pack(anchor="w", pady=2)
        ttk.Checkbutton(left, text="Incognito (InPrivate)", variable=self.var_incognito).pack(anchor="w", pady=2)

        ttk.Separator(left).pack(fill=tk.X, pady=8)
        ttk.Button(left, text="1) Initializeaza & Deschide Teams (Login)", command=self._init_and_open).pack(fill=tk.X, pady=4)
        ttk.Button(left, text="2) Încarcă lista de chat-uri", command=self._load_chats).pack(fill=tk.X, pady=4)
        ttk.Button(left, text="3) Exportă selecția", command=self._export_selected).pack(fill=tk.X, pady=4)

        ttk.Separator(left).pack(fill=tk.X, pady=8)
        ttk.Button(left, text="Selectează toate", command=self._select_all).pack(fill=tk.X, pady=2)
        ttk.Button(left, text="Deselectează tot", command=self._clear_selection).pack(fill=tk.X, pady=2)

        ttk.Separator(left).pack(fill=tk.X, pady=8)
        ttk.Button(left, text="Deschide să vezi conversațiile în web", command=self.on_open_visualizer).pack(fill=tk.X, pady=6)
        ttk.Button(left, text="Stop/Close Edge", command=self._stop_driver).pack(fill=tk.X, pady=2)
        # --- Progress bar (sub Stop/Close Edge) ---
        self.progress = ttk.Progressbar(left, mode="determinate")
        self.progress.pack(fill=tk.X, pady=6)
        

        # dreapta (listă chat-uri)
        right = ttk.Frame(self.frm_ctrl, padding=10); right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        top = ttk.Frame(right); top.pack(fill=tk.X)
        ttk.Label(top, text="Chat-uri disponibile (după login & Load)").pack(side=tk.LEFT)
        self.var_filter = tk.StringVar()
        ttk.Entry(top, textvariable=self.var_filter, width=30).pack(side=tk.RIGHT)
        ttk.Button(top, text="Filtrează", command=self._apply_filter).pack(side=tk.RIGHT, padx=5)

        self.lst = tk.Listbox(right, selectmode=tk.EXTENDED)
        self.lst.pack(fill=tk.BOTH, expand=True, pady=6)

        self.status = ttk.Label(self.frm_ctrl, text="Status: Idle", anchor="w")
        self.status.pack(fill=tk.X, side=tk.BOTTOM)

    def _build_log_tab(self):
        self.txt_log = tk.Text(self.frm_log, wrap="word")
        self.txt_log.pack(fill=tk.BOTH, expand=True)
        yscroll = ttk.Scrollbar(self.txt_log, orient="vertical", command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=yscroll.set)
        yscroll.pack(side=tk.RIGHT, fill=tk.Y)

    # -- mici utilitare --------------------------------------------------------
    def _choose_outdir(self):
        p = filedialog.askdirectory(initialdir=self.var_outdir.get() or os.getcwd(), title="Alege folder de export")
        if p:
            self.var_outdir.set(p)

    def _set_status(self, txt):
        self.status.config(text=f"Status: {txt}")
        print(f"[STATUS] {txt}\n")

    def _run_in_thread(self, target):
        t = threading.Thread(target=target, daemon=True)
        t.start()

    # -- acțiuni ---------------------------------------------------------------
    def _init_and_open(self):
        def work():
            try:
                self._set_status("Inițializare scraper...")
                self.scraper = GUITeamsCollector(
                    output_dir=self.var_outdir.get(),
                    headless=self.var_headless.get(),
                    download_images=self.var_images.get(),
                    auto_select_all=False,
                    incognito=self.var_incognito.get()
                )
                self.scraper.driver_path = self.scraper.ensure_edge_driver()
                ok = self.scraper.setup_driver()
                if not ok:
                    messagebox.showerror("Eroare", "Nu s-a putut inițializa Edge WebDriver.")
                    self._set_status("Eroare inițializare WebDriver")
                    return
                self._set_status("Deschid Teams pentru login...")
                self.scraper.navigate_to_teams()
                messagebox.showinfo("Login", "S-a deschis Microsoft Teams. Fă login/SSO, apoi apasă OK.")
                self._set_status("Aștept login finalizat...")
                self.scraper.wait_for_sso_login()
                self._set_status("Pregătit pentru încărcare chat-uri.")
            except Exception as e:
                messagebox.showerror("Eroare", str(e))
                self._set_status("Eroare la inițializare")
        self._run_in_thread(work)

    def _load_chats(self):
        if not self.scraper or not self.scraper.driver:
            messagebox.showwarning("Info", "Inițializează mai întâi (butonul 1) și autentifică-te în Teams.")
            return
        def work():
            try:
                self._set_status("Navighez la Chat și citesc lista...")
                if not self.scraper.navigate_to_chats():
                    messagebox.showerror("Eroare", "Nu pot deschide zona de Chat.")
                    self._set_status("Eroare la navigare Chat")
                    return
                self.chat_items = self.scraper.get_chat_list()
                self.chat_names = self.scraper.get_chat_names(self.chat_items)
                self._populate_list(self.chat_names)
                self._set_status(f"Încărcat: {len(self.chat_names)} chat-uri.")
            except Exception as e:
                messagebox.showerror("Eroare", str(e))
                self._set_status("Eroare la încărcarea listei")
        self._run_in_thread(work)

    def _populate_list(self, names):
        self.lst.delete(0, tk.END)
        for n in names:
            self.lst.insert(tk.END, n)

    def _apply_filter(self):
        if not self.chat_names:
            return
        f = (self.var_filter.get() or "").lower().strip()
        if not f:
            self._populate_list(self.chat_names); return
        self._populate_list([n for n in self.chat_names if f in n.lower()])

    def _indices_from_listbox(self):
        selected_values = [self.lst.get(i) for i in self.lst.curselection()]
        return sorted([self.chat_names.index(v) for v in selected_values])

    def _export_selected(self):
        if not self.scraper or not self.scraper.driver:
            messagebox.showwarning("Info", "Inițializează și încarcă lista de chat-uri.")
            return
        idx = self._indices_from_listbox()
        if not idx:
            messagebox.showinfo("Selectare", "Selectează cel puțin un chat.")
            return

        def work():
            try:
                self._set_status(f"Export in curs pentru {len(idx)} chat-uri...")

                # resetăm progress bar-ul
                self.progress["value"] = 0
                self.progress["maximum"] = len(idx)

                # Setăm selecția pentru bypass la input()
                self.scraper.gui_selected_indices = idx

                # Definim un callback thread-safe pentru progres
                def on_progress(done, total, chat_name):
                    def _ui():
                        # total poate fi trimis de scraper; ne asigurăm că maximum e corect
                        self.progress["maximum"] = max(total, 1)
                        self.progress["value"] = done
                        self._set_status(f"Salvez {done}/{total}: {chat_name}")
                    self.after(0, _ui)

                # dăm callback-ul către scraper
                self.scraper.progress_callback = on_progress

                ok = self.scraper.process_all_chats()

                if ok:
                    self.scraper.save_data()
                    # completăm bara
                    self.after(0, lambda: self.progress.configure(value=self.progress["maximum"]))
                    self._set_status("Export finalizat.")
                    messagebox.showinfo("Gata", f"Export completat in:\n{self.scraper.output_dir}")
                else:
                    self._set_status("Export oprit/eroare.")
            except Exception as e:
                messagebox.showerror("Eroare", str(e))
                self._set_status("Eroare la export")
        self._run_in_thread(work)

    def _select_all(self):
        self.lst.select_set(0, tk.END)

    def _clear_selection(self):
        self.lst.selection_clear(0, tk.END)

    # -- vizualizator web (Flask) ----------------------------------------------
    def on_open_visualizer(self):
        from tkinter import filedialog, messagebox
        import os, threading, time, webbrowser, socket
        import visualize_chat as viz

        # 1) Alege folderul cu .json
        initial = self.var_outdir.get().strip() or os.getcwd()
        chosen = filedialog.askdirectory(
            title="Alege folderul care conține fișierele .json exportate",
            initialdir=initial
        )
        if not chosen:
            return

        # 2) Setează directorul în GUI + în vizualizator (dinamic)
        self.var_outdir.set(chosen)
        try:
            if hasattr(viz, "set_export_dir"):
                viz.set_export_dir(chosen)
            else:
                os.environ["TEAMS_EXPORT_DIR"] = chosen  # fallback
        except Exception as e:
            print(f"[viz] set_export_dir error: {e}")

        # 3) Dacă vizualizatorul nostru e deja pornit, doar deschidem pagina
        if getattr(self, "_viz_thread", None) and self._viz_thread.is_alive():
            port = getattr(self, "_viz_port", 5000)
            self._set_status(f"Vizualizator actualizat pe: {chosen} (port {port})")
            webbrowser.open(f"http://127.0.0.1:{port}/")
            return

        # 4) Alege un port liber (evită conflictul cu instanțe vechi)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self._viz_port = port

        # 5) Pornește serverul Flask în thread pe portul ales
        def run_server(p):
            try:
                viz.app.run(host="127.0.0.1", port=p, debug=False, use_reloader=False)
            except OSError as e:
                print(f"[viz] server stop: {e}")

        self._viz_thread = threading.Thread(target=run_server, args=(port,), daemon=True)
        self._viz_thread.start()

        time.sleep(0.5)
        webbrowser.open(f"http://127.0.0.1:{port}/")
        self._set_status(f"Vizualizator pornit (dir: {chosen}, port {port})")


    def _stop_driver(self):
        if self.scraper and self.scraper.driver:
            try:
                self.scraper.driver.quit()
                self._set_status("Driver închis.")
            except Exception:
                pass

    def _on_close(self):
        # Threadul Flask se oprește automat la ieșirea procesului GUI.
        try:
            if self.scraper and self.scraper.driver:
                self.scraper.driver.quit()
        except Exception:
            pass
        self.destroy()

if __name__ == "__main__":
    app = App()
    app.mainloop()
