# SPDX-License-Identifier: GPL-2.0-or-later
"""Interface gráfica GTK4 para o programador CH341A (ch341prog)."""
from __future__ import annotations

import datetime
import json
import os
import signal
import sys
import threading
import time
import zlib
from pathlib import Path

import gi

# O renderizador Vulkan do GTK 4 + Mesa (AMD, buffers compactados em 3 planos)
# faz o KWin derrubar o app com "invalid buffer stride of height for plane 0"
# (Wayland Error 71). O OpenGL não tem o problema. GSK_RENDERER=vulkan reativa.
os.environ.setdefault("GSK_RENDERER", "gl")

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from . import APP_NAME  # noqa: E402
from .ch341 import CH341, CH341Error, I2C_SPEEDS, logic_5v_note  # noqa: E402
from .chipdb import KINDS, Chip, ChipDB  # noqa: E402
from .i18n import _, set_language, get_language, LANGUAGES  # noqa: E402
from .memories import I2cEeprom, MemoryError_, Microwire, SpiEeprom, SpiNor  # noqa: E402
from . import flashrom_backend  # noqa: E402
from .flashrom_backend import FlashromSpi  # noqa: E402
from .paths import config_dir, is_root  # noqa: E402
from .usb import USBError  # noqa: E402

APP_ID = "io.github.ch341prog"
ICON_NAME = "ch341prog"
KIND_KEYS = list(KINDS.keys())
SPEED_KEYS = list(I2C_SPEEDS.keys())
LANG_KEYS = list(LANGUAGES.keys())
CONFIG_PATH = config_dir() / "gui.json"


def auto_label() -> str:
    return _("Auto (pelo JEDEC ID)")


def themes() -> list[tuple[str, str]]:
    return [("system", _("Sistema")), ("light", _("Claro")), ("dark", _("Escuro"))]


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text())
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2))
    except OSError:
        pass  # preferência é só conveniência; não atrapalha o uso


def _desktop_user_home() -> Path | None:
    """Home do usuário dono da sessão gráfica quando rodamos como root (sudo)."""
    if not is_root():  # inclui Windows (sem geteuid)
        return None
    import pwd
    uid = os.environ.get("SUDO_UID") or os.environ.get("PKEXEC_UID")
    if uid is None:
        rt = os.environ.get("XDG_RUNTIME_DIR", "")
        try:
            uid = os.stat(rt).st_uid if rt else None
        except OSError:
            uid = None
    try:
        return Path(pwd.getpwuid(int(uid)).pw_dir) if uid not in (None, "0", 0) else None
    except (KeyError, ValueError):
        return None


def system_prefers_dark() -> bool | None:
    """Preferência do desktop (KDE/GNOME gravam isto no settings.ini do GTK 4)."""
    home = _desktop_user_home()
    if home is None:
        return None  # não-root: o próprio GTK já segue o sistema
    import configparser
    for ver in ("gtk-4.0", "gtk-3.0"):
        ini = configparser.ConfigParser()
        try:
            ini.read(home / ".config" / ver / "settings.ini")
            v = ini.get("Settings", "gtk-application-prefer-dark-theme")
            return v.strip().lower() in ("true", "1", "yes")
        except (configparser.Error, OSError):
            continue
    return None


def apply_theme(theme: str) -> None:
    """Aplica tema claro/escuro/sistema ao app inteiro."""
    settings = Gtk.Settings.get_default()
    if settings is None:
        return
    if theme == "system":
        sysdark = system_prefers_dark()
        if sysdark is not None:
            theme = "dark" if sysdark else "light"
    dark = theme == "dark"
    props = {p.name for p in settings.list_properties()}
    if "gtk-interface-color-scheme" in props:  # GTK >= 4.20
        scheme = {"dark": Gtk.InterfaceColorScheme.DARK,
                  "light": Gtk.InterfaceColorScheme.LIGHT}.get(theme, Gtk.InterfaceColorScheme.DEFAULT)
        settings.set_property("gtk-interface-color-scheme", scheme)
    else:  # GTK < 4.20
        settings.set_property("gtk-application-prefer-dark-theme", dark)
BYTES_PER_ROW = 16

_HEX_TABLE = tuple(f"{i:02X}" for i in range(256))
_ASCII_TABLE = tuple(chr(i) if 32 <= i <= 126 else "." for i in range(256))

_CSS = """
.hex-header, .hex-row, .log-view, .mono-entry {
    font-family: monospace;
    font-size: 10.5pt;
}
.hex-header {
    font-weight: bold;
    opacity: 0.75;
    padding: 4px 8px;
}
.hex-row {
    padding: 1px 8px;
}
.error-label {
    color: @error_color;
}
.warning-label {
    color: @warning_color;
    font-weight: bold;
}
"""


def _fmt_size(n: int) -> str:
    if n >= 1024 * 1024:
        if n % (1024 * 1024) == 0:
            return f"{n // (1024 * 1024)} MiB"
        return f"{n / (1024 * 1024):.2f} MiB"
    if n >= 1024:
        if n % 1024 == 0:
            return f"{n // 1024} KiB"
        return f"{n / 1024:.1f} KiB"
    return f"{n} B"


def format_hex_row(buf: bytearray | bytes, offset: int) -> str:
    """Formata uma linha de 16 bytes: OFFSET  hex ...  |ascii|."""
    chunk = buf[offset:offset + BYTES_PER_ROW]
    n = len(chunk)
    hex_parts = [_HEX_TABLE[b] for b in chunk]
    if n < BYTES_PER_ROW:
        hex_parts.extend("  " for _ in range(BYTES_PER_ROW - n))
    left = " ".join(hex_parts[:8])
    right = " ".join(hex_parts[8:])
    ascii_str = "".join(_ASCII_TABLE[b] for b in chunk)
    if n < BYTES_PER_ROW:
        ascii_str += " " * (BYTES_PER_ROW - n)
    return f"{offset:08X}  {left}  {right}  |{ascii_str}|"


def parse_hex_offset(text: str) -> int:
    """Converte string hexadecimal (ex.: '0x1A00' ou '1A00') em inteiro."""
    s = text.strip()
    if not s:
        raise ValueError(_("Informe um offset em hexadecimal."))
    if s.lower().startswith("0x"):
        s = s[2:]
    return int(s, 16)


def parse_i2c_addr(text: str) -> int:
    """Converte endereço I2C 7-bit em hexadecimal (padrão 0x50)."""
    s = text.strip()
    if not s:
        return 0x50
    if s.lower().startswith("0x"):
        s = s[2:]
    val = int(s, 16)
    if not (0x08 <= val <= 0x77):
        raise ValueError(
            _("Endereço I2C inválido: 0x{val:02X} (esperado 0x08..0x77).").format(val=val)
        )
    return val


class HexRow(GObject.Object):
    """Item leve criado sob demanda para cada linha visível no Gtk.ListView."""

    __gtype_name__ = "Ch341HexRow"

    def __init__(self, row_index: int, text: str):
        super().__init__()
        self.row_index = row_index
        self.offset = row_index * BYTES_PER_ROW
        self.text = text


class HexListModel(GObject.Object, Gio.ListModel):
    """Gio.ListModel virtualizado sobre um bytearray (suporta dumps de 32+ MiB)."""

    __gtype_name__ = "Ch341HexListModel"

    def __init__(self, buf: bytearray | None = None):
        super().__init__()
        self._buf: bytearray = buf if buf is not None else bytearray()
        self._n_items: int = self._calc_rows()

    def _calc_rows(self) -> int:
        n = len(self._buf)
        return (n + BYTES_PER_ROW - 1) // BYTES_PER_ROW if n else 0

    @property
    def buffer(self) -> bytearray:
        return self._buf

    def set_buffer(self, data: bytearray | bytes) -> None:
        old_n = self._n_items
        self._buf = data if isinstance(data, bytearray) else bytearray(data)
        self._n_items = self._calc_rows()
        self.items_changed(0, old_n, self._n_items)

    def notify_row_changed(self, row_index: int) -> None:
        if 0 <= row_index < self._n_items:
            self.items_changed(row_index, 1, 1)

    def do_get_item_type(self):
        return HexRow.__gtype__

    def do_get_n_items(self) -> int:
        return self._n_items

    def do_get_item(self, position: int):
        if position < 0 or position >= self._n_items:
            return None
        return HexRow(position, format_hex_row(self._buf, position * BYTES_PER_ROW))


class _ProgressTracker:
    """Agrupa chamadas de progress(fase, feito, total) e calcula KiB/s."""

    def __init__(self, ui_callback):
        self._ui_callback = ui_callback
        self._phase = ""
        self._t0 = time.monotonic()
        self._last_emit = 0.0
        self._last_done = 0

    def __call__(self, phase: str, done: int, total: int) -> None:
        now = time.monotonic()
        phase_changed = phase != self._phase or done < self._last_done
        if phase_changed:
            self._phase = phase
            self._t0 = now
        self._last_done = done

        force = phase_changed or done == 0 or (total > 0 and done >= total)
        if not force and (now - self._last_emit) < 0.05:
            return
        self._last_emit = now

        if total <= 1:
            if done == 0:
                GLib.idle_add(self._ui_callback, None, f"{phase}...")
            else:
                GLib.idle_add(
                    self._ui_callback, 1.0, _("{phase}: concluído").format(phase=phase)
                )
            return

        fraction = min(1.0, max(0.0, done / total))
        pct = fraction * 100.0
        elapsed = now - self._t0
        text = f"{phase}: {pct:5.1f}% ({_fmt_size(done)} / {_fmt_size(total)})"
        if elapsed > 0.05 and done > 0:
            rate_kib = (done / 1024.0) / elapsed
            text += f" — {rate_kib:.1f} KiB/s"
        GLib.idle_add(self._ui_callback, fraction, text)


class CH341Window(Gtk.ApplicationWindow):
    """Janela principal do CH341 PROGRAMMER."""

    def __init__(self, app: Gtk.Application):
        super().__init__(application=app, title=APP_NAME)
        self.set_default_size(1040, 740)

        self.db = ChipDB()
        self._chip_items: list[Chip | None] = []
        self._busy = False
        self._pulse_source: int | None = None
        self._current_file: str | None = None
        self._modified = False
        self._last_detected_chip: Chip | None = None

        self.hex_model = HexListModel()

        self._config = load_config()
        apply_theme(self._config.get("theme", "system"))
        self._install_css()
        self._build_ui()
        self._refresh_chips()
        self._update_options_sensitivity()
        self._update_title_and_summary()

        self.connect("close-request", self._on_close_request)
        self._log(
            _(
                "Banco carregado com {n} chips. "
                "Pronto — selecione o chip ou clique em Detectar."
            ).format(n=len(self.db.chips))
        )
        self._log(logic_5v_note())

    # ------------------------------------------------------------ CSS / UI
    def _current_engine(self) -> str:
        return "flashrom" if self.engine_dd.get_selected() == 1 and self._flashrom_ok else "ch341prog"

    def _on_engine_changed(self, _dd, _pspec) -> None:
        self._config["engine"] = self._current_engine()
        save_config(self._config)
        self._log(_("Motor SPI: {engine}").format(engine=self._config["engine"]))

    def _on_theme_changed(self, dd, _pspec) -> None:
        idx = dd.get_selected()
        theme_list = themes()
        theme = theme_list[idx][0] if 0 <= idx < len(theme_list) else "system"
        apply_theme(theme)
        self._config["theme"] = theme
        save_config(self._config)

    def _on_lang_changed(self, dd, _pspec) -> None:
        idx = dd.get_selected()
        lang = LANG_KEYS[idx] if 0 <= idx < len(LANG_KEYS) else "auto"
        if lang == self._config.get("lang", "auto"):
            return
        self._config["lang"] = lang
        save_config(self._config)
        self._show_info(
            "Idioma / Language",
            "Reinicie o CH341 PROGRAMMER para aplicar o idioma.\n"
            "Restart CH341 PROGRAMMER to apply the language.",
        )

    def _install_css(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        provider = Gtk.CssProvider()
        if hasattr(provider, "load_from_string"):
            provider.load_from_string(_CSS)
        else:
            provider.load_from_data(_CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_margin_top(10)
        root.set_margin_bottom(10)
        root.set_margin_start(10)
        root.set_margin_end(10)
        self.set_child(root)

        # ---- 1. Seleção de tipo, busca e chip ----
        top_grid = Gtk.Grid(column_spacing=8, row_spacing=6)
        root.append(top_grid)

        kind_lbl = Gtk.Label(label=_("Tipo:"), xalign=1.0)
        self.kind_dd = Gtk.DropDown(
            model=Gtk.StringList.new([KINDS[k] for k in KIND_KEYS])
        )
        self.kind_dd.set_selected(0)
        self.kind_dd.connect("notify::selected", self._on_kind_changed)

        search_lbl = Gtk.Label(label=_("Buscar:"), xalign=1.0)
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text(_("Nome, fabricante ou ID JEDEC..."))
        self.search_entry.set_hexpand(True)
        self.search_entry.connect("search-changed", self._on_search_changed)

        self.chip_count_lbl = Gtk.Label(label="", xalign=1.0)
        self.chip_count_lbl.add_css_class("dim-label")

        chip_lbl = Gtk.Label(label="Chip:", xalign=1.0)
        self.chip_dd = Gtk.DropDown()
        self.chip_dd.set_hexpand(True)
        self.chip_dd.connect("notify::selected", self._on_chip_changed)

        vcc_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        vcc_title = Gtk.Label(label=_("Tensão do chip:"), xalign=1.0)
        self.vcc_warn_lbl = Gtk.Label(label="—", xalign=0.0)
        self.vcc_warn_lbl.set_tooltip_text(
            _(
                "Tensão de alimentação esperada pelo chip, segundo o banco de dados.\n"
                "O CH341A não mede tensão: confira o jumper (3.3/5 V) ou o adaptador 1.8 V."
            )
        )
        vcc_box.append(vcc_title)
        vcc_box.append(self.vcc_warn_lbl)

        top_grid.attach(kind_lbl, 0, 0, 1, 1)
        top_grid.attach(self.kind_dd, 1, 0, 1, 1)
        top_grid.attach(search_lbl, 2, 0, 1, 1)
        top_grid.attach(self.search_entry, 3, 0, 1, 1)
        top_grid.attach(self.chip_count_lbl, 4, 0, 1, 1)

        top_grid.attach(chip_lbl, 0, 1, 1, 1)
        top_grid.attach(self.chip_dd, 1, 1, 3, 1)
        top_grid.attach(vcc_box, 4, 1, 1, 1)

        # ---- 2. Botões de ação ----
        btn_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        root.append(btn_bar)

        self.btn_detect = Gtk.Button(label=_("Detectar"))
        self.btn_read = Gtk.Button(label=_("Ler"))
        self.btn_erase = Gtk.Button(label=_("Apagar"))
        self.btn_write = Gtk.Button(label=_("Gravar"))
        self.btn_verify = Gtk.Button(label=_("Verificar"))
        self.btn_blank = Gtk.Button(label=_("Checar vazio"))
        self.btn_open = Gtk.Button(label=_("Abrir arquivo"))
        self.btn_save = Gtk.Button(label=_("Salvar arquivo"))

        self.btn_write.add_css_class("suggested-action")
        self.btn_erase.add_css_class("destructive-action")

        self.btn_detect.connect("clicked", self._on_detect)
        self.btn_read.connect("clicked", self._on_read)
        self.btn_erase.connect("clicked", self._on_erase)
        self.btn_write.connect("clicked", self._on_write)
        self.btn_verify.connect("clicked", self._on_verify)
        self.btn_blank.connect("clicked", self._on_blank_check)
        self.btn_open.connect("clicked", self._on_open_file)
        self.btn_save.connect("clicked", self._on_save_file)

        for b in (
            self.btn_detect,
            self.btn_read,
            self.btn_erase,
            self.btn_write,
            self.btn_verify,
            self.btn_blank,
        ):
            btn_bar.append(b)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        btn_bar.append(spacer)

        btn_bar.append(self.btn_open)
        btn_bar.append(self.btn_save)

        self._action_buttons = [
            self.btn_detect,
            self.btn_read,
            self.btn_erase,
            self.btn_write,
            self.btn_verify,
            self.btn_blank,
            self.btn_open,
            self.btn_save,
        ]

        # ---- 3. Opções ----
        opt_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        root.append(opt_box)

        speed_lbl = Gtk.Label(label=_("Velocidade I2C:"))
        self.speed_dd = Gtk.DropDown(model=Gtk.StringList.new(SPEED_KEYS))
        self.speed_dd.set_selected(SPEED_KEYS.index("100k"))
        self.speed_dd.set_tooltip_text(
            _("Velocidade do barramento I2C (também influencia o clock SPI no CH341A)")
        )

        addr_lbl = Gtk.Label(label=_("Endereço I2C:"))
        self.i2c_addr_entry = Gtk.Entry()
        self.i2c_addr_entry.set_text("0x50")
        self.i2c_addr_entry.set_width_chars(7)
        self.i2c_addr_entry.set_max_length(6)
        self.i2c_addr_entry.add_css_class("mono-entry")
        self.i2c_addr_entry.set_tooltip_text(
            _("Endereço 7-bit em hexadecimal (padrão 0x50)")
        )

        self.mw_le_check = Gtk.CheckButton(label="Microwire little-endian (x16)")
        self.erase_first_check = Gtk.CheckButton(
            label=_("Apagar chip inteiro antes de gravar")
        )

        opt_box.append(speed_lbl)
        opt_box.append(self.speed_dd)
        opt_box.append(addr_lbl)
        opt_box.append(self.i2c_addr_entry)
        opt_box.append(self.mw_le_check)
        opt_box.append(self.erase_first_check)

        opt_box.append(Gtk.Label(label=_("Motor SPI:")))
        self.engine_dd = Gtk.DropDown(model=Gtk.StringList.new(["ch341prog", "flashrom"]))
        self._flashrom_ok = flashrom_backend.available()
        if self._config.get("engine") == "flashrom" and self._flashrom_ok:
            self.engine_dd.set_selected(1)
        engine_tip = _(
            "ch341prog: driver próprio. flashrom: usa o flashrom instalado "
            "(melhor para chips SPI com tratamento especial)."
        )
        if not self._flashrom_ok:
            engine_tip += "\n" + _("flashrom não encontrado no PATH.")
        self.engine_dd.set_tooltip_text(engine_tip)
        self.engine_dd.connect("notify::selected", self._on_engine_changed)
        opt_box.append(self.engine_dd)

        theme_spacer = Gtk.Box()
        theme_spacer.set_hexpand(True)
        opt_box.append(theme_spacer)
        opt_box.append(Gtk.Label(label=_("Tema:")))
        theme_list = themes()
        self.theme_dd = Gtk.DropDown(model=Gtk.StringList.new([t[1] for t in theme_list]))
        keys = [t[0] for t in theme_list]
        current = self._config.get("theme", "system")
        self.theme_dd.set_selected(keys.index(current) if current in keys else 0)
        self.theme_dd.connect("notify::selected", self._on_theme_changed)
        opt_box.append(self.theme_dd)

        opt_box.append(Gtk.Label(label=_("Idioma:")))
        self.lang_dd = Gtk.DropDown(
            model=Gtk.StringList.new([LANGUAGES[k] for k in LANG_KEYS])
        )
        current_lang = self._config.get("lang", "auto")
        self.lang_dd.set_selected(
            LANG_KEYS.index(current_lang) if current_lang in LANG_KEYS else 0
        )
        self.lang_dd.connect("notify::selected", self._on_lang_changed)
        opt_box.append(self.lang_dd)

        root.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # ---- 4. Painel divisível: Editor Hex (em cima) + Log (embaixo) ----
        paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        paned.set_vexpand(True)
        paned.set_resize_start_child(True)
        paned.set_resize_end_child(False)
        paned.set_shrink_start_child(False)
        paned.set_shrink_end_child(False)
        root.append(paned)

        # -- Parte superior: barra do editor + cabeçalho + ListView virtualizado --
        hex_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)

        hex_toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.buffer_info_lbl = Gtk.Label(label="", xalign=0.0)
        self.buffer_info_lbl.set_hexpand(True)
        self.buffer_info_lbl.set_ellipsize(3)  # Pango.EllipsizeMode.END

        goto_lbl = Gtk.Label(label=_("Ir para offset (hex):"))
        self.goto_entry = Gtk.Entry()
        self.goto_entry.set_placeholder_text("0x000000")
        self.goto_entry.set_width_chars(11)
        self.goto_entry.add_css_class("mono-entry")
        self.goto_entry.connect("activate", self._on_goto_offset)

        self.btn_goto = Gtk.Button(label=_("Ir"))
        self.btn_goto.connect("clicked", self._on_goto_offset)

        self.btn_edit_row = Gtk.Button(label=_("Editar linha"))
        self.btn_edit_row.set_tooltip_text(
            _("Edita os 16 bytes da linha selecionada (ou dê duplo clique na linha)")
        )
        self.btn_edit_row.connect("clicked", self._on_edit_selected_row)

        hex_toolbar.append(self.buffer_info_lbl)
        hex_toolbar.append(goto_lbl)
        hex_toolbar.append(self.goto_entry)
        hex_toolbar.append(self.btn_goto)
        hex_toolbar.append(self.btn_edit_row)
        hex_section.append(hex_toolbar)

        hex_frame = Gtk.Frame()
        hex_frame.set_vexpand(True)
        hex_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        hex_frame.set_child(hex_inner)

        hex_hdr = Gtk.Label(
            label="OFFSET    00 01 02 03 04 05 06 07  08 09 0A 0B 0C 0D 0E 0F  |0123456789ABCDEF|",
            xalign=0.0,
        )
        hex_hdr.add_css_class("hex-header")
        hex_inner.append(hex_hdr)
        hex_inner.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_hex_factory_setup)
        factory.connect("bind", self._on_hex_factory_bind)

        self.hex_selection = Gtk.SingleSelection(model=self.hex_model)
        self.hex_selection.set_autoselect(False)
        self.hex_selection.set_can_unselect(True)

        self.hex_view = Gtk.ListView(model=self.hex_selection, factory=factory)
        self.hex_view.set_single_click_activate(False)
        self.hex_view.connect("activate", self._on_hex_row_activate)

        hex_scroll = Gtk.ScrolledWindow()
        hex_scroll.set_vexpand(True)
        hex_scroll.set_hexpand(True)
        hex_scroll.set_min_content_height(260)
        hex_scroll.set_child(self.hex_view)
        hex_inner.append(hex_scroll)

        hex_section.append(hex_frame)
        paned.set_start_child(hex_section)

        # -- Parte inferior: progresso + log somente leitura --
        bottom_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        bottom_section.set_margin_top(6)

        self.progress_bar = Gtk.ProgressBar()
        self.progress_bar.set_show_text(True)
        self.progress_bar.set_text(_("Ocioso"))
        self.progress_bar.set_fraction(0.0)
        bottom_section.append(self.progress_bar)

        log_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        log_title = Gtk.Label(label="Status / Log", xalign=0.0)
        log_title.set_hexpand(True)
        btn_clear_log = Gtk.Button(label=_("Limpar log"))
        btn_clear_log.connect("clicked", self._on_clear_log)
        log_hdr.append(log_title)
        log_hdr.append(btn_clear_log)
        bottom_section.append(log_hdr)

        self.log_buffer = Gtk.TextBuffer()
        self.log_view = Gtk.TextView(buffer=self.log_buffer)
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_view.add_css_class("log-view")

        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_vexpand(True)
        log_scroll.set_min_content_height(130)
        log_scroll.set_child(self.log_view)

        log_frame = Gtk.Frame()
        log_frame.set_vexpand(True)
        log_frame.set_child(log_scroll)
        bottom_section.append(log_frame)

        paned.set_end_child(bottom_section)
        paned.set_position(450)

    # ------------------------------------------------------- Hex ListView
    def _on_hex_factory_setup(self, _factory, list_item: Gtk.ListItem) -> None:
        lbl = Gtk.Label(xalign=0.0)
        lbl.add_css_class("hex-row")
        list_item.set_child(lbl)

    def _on_hex_factory_bind(self, _factory, list_item: Gtk.ListItem) -> None:
        lbl = list_item.get_child()
        item: HexRow | None = list_item.get_item()
        if lbl is not None and item is not None:
            lbl.set_text(item.text)

    def _on_goto_offset(self, _widget) -> None:
        buf = self.hex_model.buffer
        if not buf:
            self._show_info(
                _("Buffer vazio"), _("Não há dados carregados no editor hex.")
            )
            return
        try:
            offset = parse_hex_offset(self.goto_entry.get_text())
        except ValueError as err:
            self._show_error(_("Offset inválido"), str(err))
            return
        if offset < 0 or offset >= len(buf):
            self._show_error(
                _("Offset fora do limite"),
                _("0x{offset:X} excede o tamanho do buffer (0x0..0x{max_off:X}).").format(
                    offset=offset, max_off=len(buf) - 1
                ),
            )
            return
        row = offset // BYTES_PER_ROW
        self.hex_selection.set_selected(row)
        if hasattr(self.hex_view, "scroll_to"):
            self.hex_view.scroll_to(
                row,
                Gtk.ListScrollFlags.FOCUS | Gtk.ListScrollFlags.SELECT,
                None,
            )
        self._log(
            _("Ir para offset 0x{offset:08X} (linha {row}).").format(
                offset=offset, row=row
            )
        )

    def _on_edit_selected_row(self, _btn) -> None:
        if self._busy:
            return
        pos = self.hex_selection.get_selected()
        if pos == Gtk.INVALID_LIST_POSITION or pos >= self.hex_model.get_n_items():
            self._show_info(
                _("Nenhuma linha selecionada"),
                _("Selecione uma linha no editor hex (ou dê duplo clique sobre ela) para editar."),
            )
            return
        self._open_edit_row_dialog(pos)

    def _on_hex_row_activate(self, _list_view, position: int) -> None:
        if self._busy:
            return
        if 0 <= position < self.hex_model.get_n_items():
            self._open_edit_row_dialog(position)

    def _open_edit_row_dialog(self, row_index: int) -> None:
        buf = self.hex_model.buffer
        offset = row_index * BYTES_PER_ROW
        chunk = buf[offset:offset + BYTES_PER_ROW]
        expected_len = len(chunk)
        if expected_len == 0:
            return

        win = Gtk.Window(
            title=_("Editar offset 0x{offset:08X}").format(offset=offset),
            transient_for=self,
            modal=True,
            resizable=False,
        )
        win.set_default_width(520)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(14)
        box.set_margin_end(14)
        win.set_child(box)

        desc = Gtk.Label(
            label=_(
                "Digite {n} bytes em hexadecimal (offset 0x{start:08X}..0x{end:08X}):"
            ).format(n=expected_len, start=offset, end=offset + expected_len - 1),
            xalign=0.0,
        )
        box.append(desc)

        entry = Gtk.Entry()
        entry.set_text(" ".join(_HEX_TABLE[b] for b in chunk))
        entry.add_css_class("mono-entry")
        box.append(entry)

        err_lbl = Gtk.Label(label="", xalign=0.0)
        err_lbl.add_css_class("error-label")
        err_lbl.set_visible(False)
        box.append(err_lbl)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_box.set_halign(Gtk.Align.END)
        btn_cancel = Gtk.Button(label=_("Cancelar"))
        btn_apply = Gtk.Button(label=_("Aplicar"))
        btn_apply.add_css_class("suggested-action")
        btn_box.append(btn_cancel)
        btn_box.append(btn_apply)
        box.append(btn_box)

        def do_apply(*_args):
            raw = "".join(entry.get_text().split())
            if len(raw) != expected_len * 2:
                err_lbl.set_text(
                    _(
                        "Esperados exatamente {n} bytes ({digits} dígitos hex); "
                        "recebidos {got} dígitos."
                    ).format(n=expected_len, digits=expected_len * 2, got=len(raw))
                )
                err_lbl.set_visible(True)
                return
            try:
                new_bytes = bytes.fromhex(raw)
            except ValueError:
                err_lbl.set_text(_("Conteúdo contém caracteres hexadecimais inválidos."))
                err_lbl.set_visible(True)
                return

            if new_bytes != bytes(buf[offset:offset + expected_len]):
                buf[offset:offset + expected_len] = new_bytes
                self.hex_model.notify_row_changed(row_index)
                self._modified = True
                self._update_title_and_summary()
                self._log(
                    _("Buffer editado em 0x{offset:08X}: {hexdata}").format(
                        offset=offset, hexdata=new_bytes.hex(" ").upper()
                    )
                )
            win.close()

        btn_cancel.connect("clicked", lambda *_: win.close())
        btn_apply.connect("clicked", do_apply)
        entry.connect("activate", do_apply)

        key_ctrl = Gtk.EventControllerKey()

        def on_key(_ctrl, keyval, _keycode, _state):
            if keyval == Gdk.KEY_Escape:
                win.close()
                return True
            return False

        key_ctrl.connect("key-pressed", on_key)
        win.add_controller(key_ctrl)

        win.present()
        entry.grab_focus()

    # ---------------------------------------------------- Seleção de chip
    def _current_kind(self) -> str:
        idx = self.kind_dd.get_selected()
        if 0 <= idx < len(KIND_KEYS):
            return KIND_KEYS[idx]
        return "spi"

    def _current_chip(self) -> Chip | None:
        idx = self.chip_dd.get_selected()
        if 0 <= idx < len(self._chip_items):
            return self._chip_items[idx]
        return None

    def _current_speed(self) -> str:
        idx = self.speed_dd.get_selected()
        if 0 <= idx < len(SPEED_KEYS):
            return SPEED_KEYS[idx]
        return "100k"

    def _on_kind_changed(self, _dd, _pspec) -> None:
        if self.search_entry.get_text():
            self.search_entry.set_text("")
        self._refresh_chips()
        self._update_options_sensitivity()

    def _on_search_changed(self, _entry) -> None:
        self._refresh_chips()

    def _on_chip_changed(self, _dd, _pspec) -> None:
        self._update_vcc_warning()

    def _refresh_chips(self) -> None:
        kind = self._current_kind()
        query = self.search_entry.get_text().strip()
        chips = self.db.search(query, kind=kind) if query else self.db.by_kind(kind)

        items: list[Chip | None] = []
        labels: list[str] = []
        auto = auto_label()
        if kind == "spi" and (not query or query.lower() in auto.lower()):
            items.append(None)
            labels.append(auto)

        for chip in chips:
            items.append(chip)
            labels.append(chip.label())

        self._chip_items = items
        self.chip_dd.set_model(Gtk.StringList.new(labels))
        if labels:
            self.chip_dd.set_selected(0)
        self.chip_count_lbl.set_text(
            f"{len(chips)} chip" if len(chips) == 1 else f"{len(chips)} chips"
        )
        self._update_vcc_warning()

    def _update_vcc_warning(self) -> None:
        chip = self._current_chip()
        suffix = ""
        if chip is None and self._current_kind() == "spi":
            # modo Auto: mostra o último chip detectado, se houver
            chip = getattr(self, "_last_detected_chip", None)
            if chip is not None and chip.kind == "spi":
                suffix = " " + _("(detectado)")
            else:
                chip = None
        lbl = self.vcc_warn_lbl
        lbl.remove_css_class("warning-label")
        lbl.remove_css_class("dim-label")
        if chip is None:
            lbl.set_text(_("detecte o chip") if self._current_kind() == "spi" else "—")
            lbl.add_css_class("dim-label")
        elif not chip.vcc_text():
            lbl.set_text(_("não informada") + suffix)
            lbl.add_css_class("dim-label")
        else:
            text = chip.vcc_text() + suffix
            if chip.vcc == "1.8":
                text = _("⚠ {vcc} — use adaptador 1.8 V!").format(vcc=text)
                lbl.add_css_class("warning-label")
            lbl.set_text(text)

    def _update_options_sensitivity(self) -> None:
        kind = self._current_kind()
        enabled = not self._busy
        self.kind_dd.set_sensitive(enabled)
        self.search_entry.set_sensitive(enabled)
        self.chip_dd.set_sensitive(enabled)
        self.speed_dd.set_sensitive(enabled)
        self.i2c_addr_entry.set_sensitive(enabled and kind == "i2c")
        self.mw_le_check.set_sensitive(enabled and kind == "mw")
        self.erase_first_check.set_sensitive(enabled and kind == "spi")
        self.engine_dd.set_sensitive(enabled and kind == "spi" and self._flashrom_ok)
        self.btn_edit_row.set_sensitive(enabled)
        for btn in self._action_buttons:
            btn.set_sensitive(enabled)

    # -------------------------------------------------- Título / Buffer / Log
    def _update_title_and_summary(self) -> None:
        buf = self.hex_model.buffer
        if not buf:
            self.set_title(f"{APP_NAME} — " + _("Sem dados"))
            self.buffer_info_lbl.set_text(_("Buffer vazio"))
            return
        crc = zlib.crc32(buf) & 0xFFFFFFFF
        name = self._current_file or _("[sem arquivo]")
        mod = "*" if self._modified else ""
        sz_txt = f"{_fmt_size(len(buf))} ({len(buf)} B)"
        summary = f"{name}{mod} — {sz_txt} — CRC32: {crc:08X}"
        self.set_title(f"{APP_NAME} — {summary}")
        self.buffer_info_lbl.set_text(f"Buffer: {summary}")

    def _set_buffer(
        self, data: bytes | bytearray, filename: str | None, modified: bool = False
    ) -> None:
        self.hex_model.set_buffer(data)
        self._current_file = filename
        self._modified = modified
        self._update_title_and_summary()

    def _log(self, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        lines = msg.splitlines() or [""]
        formatted = "\n".join(
            f"[{ts}] {line}" if i == 0 else f"           {line}"
            for i, line in enumerate(lines)
        )
        end_iter = self.log_buffer.get_end_iter()
        if self.log_buffer.get_char_count() > 0:
            self.log_buffer.insert(end_iter, "\n" + formatted)
        else:
            self.log_buffer.insert(end_iter, formatted)
        mark = self.log_buffer.get_insert()
        self.log_buffer.move_mark(mark, self.log_buffer.get_end_iter())
        self.log_view.scroll_mark_onscreen(mark)

    def _log_async(self, msg: str) -> None:
        GLib.idle_add(self._log, msg)

    def _on_clear_log(self, _btn) -> None:
        self.log_buffer.set_text("")

    # ---------------------------------------------------- Diálogos / Progresso
    def _show_alert(self, title: str, detail: str) -> None:
        dlg = Gtk.AlertDialog()
        dlg.set_message(title)
        dlg.set_detail(detail)
        dlg.set_buttons(["OK"])
        dlg.set_cancel_button(0)
        dlg.set_default_button(0)
        dlg.set_modal(True)
        dlg.show(self)

    def _show_error(self, title: str, detail: str) -> None:
        self._log(_("ERRO — {title}: {detail}").format(title=title, detail=detail))
        self._show_alert(title, detail)

    def _show_info(self, title: str, detail: str) -> None:
        self._show_alert(title, detail)

    def _stop_pulse(self) -> None:
        if self._pulse_source is not None:
            GLib.source_remove(self._pulse_source)
            self._pulse_source = None

    def _on_pulse_tick(self) -> bool:
        if not self._busy:
            self._pulse_source = None
            return False
        self.progress_bar.pulse()
        return True

    def _update_progress_ui(self, fraction: float | None, text: str) -> bool:
        self.progress_bar.set_text(text)
        if fraction is None:
            if self._pulse_source is None:
                self._pulse_source = GLib.timeout_add(120, self._on_pulse_tick)
            self.progress_bar.pulse()
        else:
            self._stop_pulse()
            self.progress_bar.set_fraction(fraction)
        return False

    def _set_busy(self, busy: bool, status_text: str | None = None) -> None:
        self._busy = busy
        if not busy:
            self._stop_pulse()
        if status_text is not None:
            self.progress_bar.set_text(status_text)
            if not busy:
                self.progress_bar.set_fraction(0.0)
        self._update_options_sensitivity()

    def _on_close_request(self, _win) -> bool:
        if not self._busy:
            return False
        self._show_info(
            _("Operação em andamento"),
            _("Aguarde a conclusão da operação atual com o CH341A antes de fechar."),
        )
        return True

    # ------------------------------------------- Hardware / Execução em thread
    def _collect_params(self) -> tuple[str, Chip | None, str, int, bool, bool]:
        kind = self._current_kind()
        chip = self._current_chip()
        if kind != "spi" and chip is None:
            raise MemoryError_(
                _("Nenhum chip selecionado. Ajuste a busca e escolha um chip na lista.")
            )
        speed = self._current_speed()
        i2c_addr = parse_i2c_addr(self.i2c_addr_entry.get_text()) if kind == "i2c" else 0x50
        mw_le = self.mw_le_check.get_active()
        erase_first = self.erase_first_check.get_active()
        return kind, chip, speed, i2c_addr, mw_le, erase_first

    def _make_memory(
        self, dev: CH341, kind: str, chip: Chip | None, i2c_addr: int, mw_le: bool
    ):
        if kind == "spi":
            return SpiNor(dev, chip, self.db)
        if chip is None:
            raise MemoryError_(_("Selecione um chip antes de continuar."))
        if kind == "spi_eeprom":
            return SpiEeprom(dev, chip)
        if kind == "i2c":
            return I2cEeprom(dev, chip, addr=i2c_addr)
        if kind == "mw":
            return Microwire(dev, chip, little_endian=mw_le)
        raise MemoryError_(_("Tipo de memória desconhecido: {kind}").format(kind=kind))

    def _run_op(self, op_name: str, worker_fn, on_done) -> None:
        if self._busy:
            return
        try:
            params = self._collect_params()
        except (ValueError, MemoryError_) as err:
            self._show_error(_("Parâmetros inválidos"), str(err))
            return

        kind, chip, speed, i2c_addr, mw_le, erase_first = params
        use_flashrom = kind == "spi" and self._current_engine() == "flashrom"
        self._set_busy(True, f"{op_name}...")
        self.progress_bar.set_fraction(0.0)
        self._log(_("Iniciando: {op}...").format(op=op_name))

        tracker = _ProgressTracker(self._update_progress_ui)

        def thread_main() -> None:
            try:
                if use_flashrom:
                    # o flashrom abre o CH341A sozinho: não segurar o USB aqui
                    mem = FlashromSpi(chip, self.db)
                    result = worker_fn(mem, tracker, erase_first)
                else:
                    with CH341(i2c_speed=speed) as dev:
                        mem = self._make_memory(dev, kind, chip, i2c_addr, mw_le)
                        result = worker_fn(mem, tracker, erase_first)
            except (CH341Error, USBError, MemoryError_, OSError, ValueError) as err:
                GLib.idle_add(self._finish_op_error, op_name, str(err))
                return
            except Exception as err:  # noqa: BLE001 - exibe qualquer erro sem travar a UI
                GLib.idle_add(self._finish_op_error, op_name, f"{type(err).__name__}: {err}")
                return
            GLib.idle_add(self._finish_op_ok, op_name, result, on_done)

        threading.Thread(target=thread_main, daemon=True).start()

    def _finish_op_error(self, op_name: str, message: str) -> bool:
        self._set_busy(False, _("Erro em: {op}").format(op=op_name))
        self._show_error(_("Falha em {op}").format(op=op_name), message)
        return False

    def _finish_op_ok(self, op_name: str, result, on_done) -> bool:
        self._set_busy(False, _("Concluído: {op}").format(op=op_name))
        self.progress_bar.set_fraction(1.0)
        if on_done is not None:
            on_done(result)
        return False

    def _detect_and_log(self, mem) -> str:
        info = mem.detect()
        self._log_async(_("Detectado: {info}").format(info=info))
        if mem.chip is not None and mem.chip.vcc == "1.8":
            self._log_async(
                _("ATENÇÃO: chip de 1.8V! Certifique-se de usar adaptador 1.8V no CH341A.")
            )
        return info

    # ---------------------------------------------------- Ações dos botões
    def _on_detect(self, _btn) -> None:
        def work(mem, _prog, _erase_first):
            info = self._detect_and_log(mem)
            return info, mem.chip, mem.size

        def done(res):
            info, chip, _size = res
            self._last_detected_chip = chip
            self._update_vcc_warning()
            self._show_info(_("Chip detectado"), info)

        self._run_op(_("Detectar"), work, done)

    def _on_read(self, _btn) -> None:
        def work(mem, prog, _erase_first):
            self._detect_and_log(mem)
            t0 = time.monotonic()
            data = mem.read(prog)
            elapsed = time.monotonic() - t0
            return data, mem.chip, mem.size, elapsed

        def done(res):
            data, chip, size, elapsed = res
            self._last_detected_chip = chip
            self._update_vcc_warning()
            label = f"[chip {chip.name}]" if chip is not None else _("[leitura do chip]")
            self._set_buffer(data, label, modified=False)
            crc = zlib.crc32(data) & 0xFFFFFFFF
            rate = (len(data) / 1024.0 / elapsed) if elapsed > 0 else 0.0
            self._log(
                _(
                    "Leitura concluída: {size_fmt} ({size_bytes} B, "
                    "chip {chip_size}) em {elapsed:.2f} s ({rate:.1f} KiB/s) — CRC32 {crc:08X}."
                ).format(
                    size_fmt=_fmt_size(len(data)),
                    size_bytes=len(data),
                    chip_size=_fmt_size(size),
                    elapsed=elapsed,
                    rate=rate,
                    crc=crc,
                )
            )

        self._run_op(_("Ler"), work, done)

    def _on_erase(self, _btn) -> None:
        if self._busy:
            return
        try:
            _kind, chip, _speed, _addr, _le, _ef = self._collect_params()
        except (ValueError, MemoryError_) as err:
            self._show_error(_("Parâmetros inválidos"), str(err))
            return

        chip_desc = chip.label() if chip is not None else auto_label()
        dlg = Gtk.AlertDialog()
        dlg.set_message(_("Apagar chip?"))
        dlg.set_detail(
            _(
                "Todo o conteúdo do chip ({chip}) será apagado (preenchido com 0xFF). "
                "Esta operação não pode ser desfeita."
            ).format(chip=chip_desc)
        )
        dlg.set_buttons([_("Cancelar"), _("Apagar")])
        dlg.set_cancel_button(0)
        dlg.set_default_button(0)
        dlg.set_modal(True)

        def on_choice(source, result):
            try:
                idx = source.choose_finish(result)
            except GLib.Error:
                return
            if idx != 1:
                return

            def work(mem, prog, _erase_first):
                self._detect_and_log(mem)
                t0 = time.monotonic()
                mem.erase(prog)
                return mem.chip, time.monotonic() - t0

            def done(res):
                detected_chip, elapsed = res
                self._last_detected_chip = detected_chip
                self._update_vcc_warning()
                msg = _("Chip apagado com sucesso em {elapsed:.2f} s.").format(
                    elapsed=elapsed
                )
                self._log(msg)
                self._show_info(_("Apagar"), msg)

            self._run_op(_("Apagar"), work, done)

        dlg.choose(self, None, on_choice)

    def _on_write(self, _btn) -> None:
        if self._busy:
            return
        buf = self.hex_model.buffer
        if not buf:
            self._show_error(
                _("Buffer vazio"),
                _("Carregue um arquivo ou leia um chip antes de gravar."),
            )
            return
        try:
            kind, chip, _speed, _addr, _le, erase_first = self._collect_params()
        except (ValueError, MemoryError_) as err:
            self._show_error(_("Parâmetros inválidos"), str(err))
            return

        if chip is not None and len(buf) != chip.size:
            self._show_error(
                _("Tamanho incompatível"),
                _(
                    "O buffer tem {buf_len} bytes ({buf_fmt}), mas o chip "
                    "selecionado ({chip_name}) tem {chip_len} bytes ({chip_fmt})."
                ).format(
                    buf_len=len(buf),
                    buf_fmt=_fmt_size(len(buf)),
                    chip_name=chip.name,
                    chip_len=chip.size,
                    chip_fmt=_fmt_size(chip.size),
                ),
            )
            return

        crc = zlib.crc32(buf) & 0xFFFFFFFF
        chip_desc = chip.label() if chip is not None else auto_label()
        extra_note = ""
        if kind == "spi" and erase_first:
            extra_note = "\n" + _("Modo: apagar o chip inteiro antes de gravar.")
        if chip is not None and chip.vcc == "1.8":
            extra_note += "\n" + _(
                "ATENÇÃO: chip 1.8V — confirme o uso do adaptador 1.8V!"
            )

        dlg = Gtk.AlertDialog()
        dlg.set_message(_("Confirmar gravação no chip?"))
        dlg.set_detail(
            _(
                "Chip: {chip}\n"
                "Buffer: {size_fmt} ({size_bytes} bytes) — CRC32 {crc:08X}"
                "{extra}\n\n"
                "Após a gravação o conteúdo será verificado automaticamente."
            ).format(
                chip=chip_desc,
                size_fmt=_fmt_size(len(buf)),
                size_bytes=len(buf),
                crc=crc,
                extra=extra_note,
            )
        )
        dlg.set_buttons([_("Cancelar"), _("Gravar")])
        dlg.set_cancel_button(0)
        dlg.set_default_button(0)
        dlg.set_modal(True)

        def on_choice(source, result):
            try:
                idx = source.choose_finish(result)
            except GLib.Error:
                return
            if idx != 1:
                return

            payload = bytes(self.hex_model.buffer)

            def work(mem, prog, do_erase_first):
                self._detect_and_log(mem)
                t0 = time.monotonic()
                mem.write(payload, prog, erase_first=do_erase_first)
                t_write = time.monotonic() - t0
                self._log_async(
                    _(
                        "Gravação finalizada em {elapsed:.2f} s. Iniciando verificação..."
                    ).format(elapsed=t_write)
                )
                diffs = mem.verify(payload, prog)
                t_total = time.monotonic() - t0
                return mem.chip, diffs, t_write, t_total

            def done(res):
                detected_chip, diffs, t_write, t_total = res
                self._last_detected_chip = detected_chip
                self._update_vcc_warning()
                if not diffs:
                    msg = _(
                        "Gravação ({t_write:.2f} s) e verificação concluídas com sucesso "
                        "(total {t_total:.2f} s). Nenhuma diferença encontrada."
                    ).format(t_write=t_write, t_total=t_total)
                    self._log(msg)
                    self._show_info(_("Gravação concluída"), msg)
                else:
                    offs = ", ".join(f"0x{a:08X}" for a in diffs)
                    msg = _(
                        "Verificação FALHOU após gravação! "
                        "Primeiros offsets diferentes ({n}): {offs}"
                    ).format(n=len(diffs), offs=offs)
                    self._show_error(_("Falha na verificação"), msg)

            self._run_op(_("Gravar e verificar"), work, done)

        dlg.choose(self, None, on_choice)

    def _on_verify(self, _btn) -> None:
        if self._busy:
            return
        buf = self.hex_model.buffer
        if not buf:
            self._show_error(
                _("Buffer vazio"),
                _("Carregue um arquivo ou leia um chip antes de verificar."),
            )
            return

        payload = bytes(buf)

        def work(mem, prog, _erase_first):
            self._detect_and_log(mem)
            t0 = time.monotonic()
            diffs = mem.verify(payload, prog)
            return mem.chip, diffs, time.monotonic() - t0

        def done(res):
            detected_chip, diffs, elapsed = res
            self._last_detected_chip = detected_chip
            self._update_vcc_warning()
            if not diffs:
                msg = _(
                    "Verificação OK ({elapsed:.2f} s): conteúdo idêntico ao buffer."
                ).format(elapsed=elapsed)
                self._log(msg)
                self._show_info(_("Verificação OK"), msg)
            else:
                offs = ", ".join(f"0x{a:08X}" for a in diffs)
                msg = _(
                    "Conteúdo diferente do buffer ({elapsed:.2f} s). "
                    "Primeiros offsets diferentes ({n}): {offs}"
                ).format(elapsed=elapsed, n=len(diffs), offs=offs)
                self._show_error(_("Diferenças encontradas"), msg)

        self._run_op(_("Verificar"), work, done)

    def _on_blank_check(self, _btn) -> None:
        def work(mem, prog, _erase_first):
            self._detect_and_log(mem)
            t0 = time.monotonic()
            is_blank = mem.blank_check(prog)
            return mem.chip, is_blank, time.monotonic() - t0

        def done(res):
            detected_chip, is_blank, elapsed = res
            self._last_detected_chip = detected_chip
            self._update_vcc_warning()
            if is_blank:
                msg = _(
                    "Chip vazio (todos os bytes são 0xFF) — checado em {elapsed:.2f} s."
                ).format(elapsed=elapsed)
                self._log(msg)
                self._show_info(_("Checar vazio"), msg)
            else:
                msg = _(
                    "Chip NÃO está vazio (há bytes diferentes de 0xFF) — {elapsed:.2f} s."
                ).format(elapsed=elapsed)
                self._log(msg)
                self._show_info(_("Checar vazio"), msg)

        self._run_op(_("Checar vazio"), work, done)

    # ---------------------------------------------------- Abrir / Salvar
    def _build_file_filters(self) -> tuple[Gio.ListStore, Gtk.FileFilter]:
        store = Gio.ListStore.new(Gtk.FileFilter)
        f_bin = Gtk.FileFilter()
        f_bin.set_name(_("Imagens binárias (*.bin, *.rom, *.eep, *.img)"))
        for pattern in ("*.bin", "*.rom", "*.eep", "*.img", "*.fw"):
            f_bin.add_pattern(pattern)
        f_all = Gtk.FileFilter()
        f_all.set_name(_("Todos os arquivos"))
        f_all.add_pattern("*")
        store.append(f_bin)
        store.append(f_all)
        return store, f_bin

    def _on_open_file(self, _btn) -> None:
        if self._busy:
            return
        dlg = Gtk.FileDialog()
        dlg.set_title(_("Abrir arquivo"))
        filters, default_filter = self._build_file_filters()
        dlg.set_filters(filters)
        dlg.set_default_filter(default_filter)

        def on_opened(source, result):
            try:
                gfile = source.open_finish(result)
            except GLib.Error as err:
                if err.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    return
                self._show_error(_("Erro ao abrir arquivo"), str(err))
                return
            path_str = gfile.get_path()
            if not path_str:
                self._show_error(
                    _("Erro ao abrir arquivo"), _("Caminho de arquivo inválido.")
                )
                return
            try:
                data = Path(path_str).read_bytes()
            except OSError as err:
                self._show_error(_("Erro ao ler arquivo"), str(err))
                return
            self._set_buffer(data, Path(path_str).name, modified=False)
            crc = zlib.crc32(data) & 0xFFFFFFFF
            self._log(
                _(
                    "Arquivo carregado: {path} — {size_fmt} ({size_bytes} B) — CRC32 {crc:08X}."
                ).format(
                    path=path_str,
                    size_fmt=_fmt_size(len(data)),
                    size_bytes=len(data),
                    crc=crc,
                )
            )

        dlg.open(self, None, on_opened)

    def _on_save_file(self, _btn) -> None:
        if self._busy:
            return
        buf = self.hex_model.buffer
        if not buf:
            self._show_info(_("Buffer vazio"), _("Não há dados para salvar."))
            return

        dlg = Gtk.FileDialog()
        dlg.set_title(_("Salvar arquivo"))
        filters, default_filter = self._build_file_filters()
        dlg.set_filters(filters)
        dlg.set_default_filter(default_filter)

        suggested = "dump.bin"
        if self._current_file and not self._current_file.startswith("["):
            suggested = self._current_file
        elif self._last_detected_chip is not None:
            safe_name = self._last_detected_chip.name.replace("/", "_").replace(" ", "_")
            suggested = f"{safe_name}.bin"
        elif self._current_chip() is not None:
            safe_name = self._current_chip().name.replace("/", "_").replace(" ", "_")
            suggested = f"{safe_name}.bin"
        dlg.set_initial_name(suggested)

        def on_saved(source, result):
            try:
                gfile = source.save_finish(result)
            except GLib.Error as err:
                if err.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    return
                self._show_error(_("Erro ao salvar arquivo"), str(err))
                return
            path_str = gfile.get_path()
            if not path_str:
                self._show_error(
                    _("Erro ao salvar arquivo"), _("Caminho de arquivo inválido.")
                )
                return
            try:
                Path(path_str).write_bytes(bytes(self.hex_model.buffer))
            except OSError as err:
                self._show_error(_("Erro ao gravar arquivo"), str(err))
                return
            self._current_file = Path(path_str).name
            self._modified = False
            self._update_title_and_summary()
            self._log(
                _("Arquivo salvo: {path} — {size_fmt} ({size_bytes} B).").format(
                    path=path_str,
                    size_fmt=_fmt_size(len(self.hex_model.buffer)),
                    size_bytes=len(self.hex_model.buffer),
                )
            )

        dlg.save(self, None, on_saved)


class CH341App(Gtk.Application):
    """Aplicação GTK4 do CH341 PROGRAMMER."""

    def __init__(self):
        super().__init__(application_id=APP_ID)
        GLib.set_application_name(APP_NAME)

    def do_startup(self) -> None:
        set_language(load_config().get("lang", "auto"))
        Gtk.Application.do_startup(self)
        # Ícone da janela: ch341prog/data/ch341prog.png (procurado sem tema)
        display = Gdk.Display.get_default()
        if display is not None:
            theme = Gtk.IconTheme.get_for_display(display)
            theme.add_search_path(str(Path(__file__).resolve().parent / "data"))
            if theme.has_icon(ICON_NAME):
                Gtk.Window.set_default_icon_name(ICON_NAME)

        # SIGTERM/SIGHUP/SIGINT: sai pelo laço do GTK para o atexit soltar os pinos
        if hasattr(GLib, "unix_signal_add"):
            for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self._on_signal)

    def _on_signal(self) -> bool:
        self.quit()
        return GLib.SOURCE_REMOVE

    def do_activate(self) -> None:
        win = self.get_active_window()
        if win is None:
            win = CH341Window(self)
        win.present()


def main(argv=None) -> int:
    app = CH341App()
    return app.run(sys.argv if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
