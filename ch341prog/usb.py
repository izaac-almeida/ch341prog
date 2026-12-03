# SPDX-License-Identifier: GPL-2.0-or-later
"""Binding mínimo de libusb-1.0 via ctypes (sem pyusb).

Só o necessário para o CH341A: abrir por VID/PID, reivindicar a interface 0
e fazer bulk transfers síncronas. As chamadas ctypes liberam o GIL, então uma
thread pode ler enquanto outra escreve (é assim que o pipeline SPI funciona).
"""
import ctypes
import ctypes.util

from .i18n import _
from .paths import IS_WINDOWS, find_bundled

_lib = None


class USBError(IOError):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code     # código de erro da libusb (-3 = acesso negado...), se houver


def libusb_error(rc):
    """Texto do erro da libusb no idioma atual."""
    if rc == -3:
        return (_("acesso negado (no Windows: instale o driver WinUSB com driver\\zadig.exe, na pasta do programa)")
                if IS_WINDOWS else _("acesso negado (rode como root ou instale a regra udev)"))
    if rc == -5:
        return (_("não encontrado (no Windows: o CH341A precisa do driver WinUSB, veja README-windows.md)")
                if IS_WINDOWS else _("não encontrado"))
    table = {
        -1: _("erro de I/O"), -2: _("parâmetro inválido"), -4: _("dispositivo desconectado"),
        -6: _("ocupado (outro programa usando o CH341?)"), -7: "timeout", -8: "overflow",
        -9: "pipe/stall", -10: _("interrompido"), -11: _("sem memória"), -12: _("não suportado"),
        -99: _("outro erro"),
    }
    return table.get(rc, str(rc))


def lib():
    global _lib
    if _lib is None:
        if IS_WINDOWS:
            # DLL empacotada ao lado do .exe primeiro; depois o PATH do sistema
            bundled = find_bundled("libusb-1.0.dll")
            name = str(bundled) if bundled else (ctypes.util.find_library("libusb-1.0") or "libusb-1.0.dll")
        else:
            name = ctypes.util.find_library("usb-1.0") or "libusb-1.0.so.0"
        try:
            L = ctypes.CDLL(name)
        except OSError as e:
            raise USBError(_("não consegui carregar a libusb ({name}): {err}").format(name=name, err=e)) from e
        vp, i, u8p = ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_ubyte)
        L.libusb_init.argtypes = [ctypes.POINTER(vp)]
        L.libusb_exit.argtypes = [vp]
        L.libusb_open_device_with_vid_pid.argtypes = [vp, ctypes.c_uint16, ctypes.c_uint16]
        L.libusb_open_device_with_vid_pid.restype = vp
        L.libusb_close.argtypes = [vp]
        L.libusb_set_auto_detach_kernel_driver.argtypes = [vp, i]
        L.libusb_claim_interface.argtypes = [vp, i]
        L.libusb_release_interface.argtypes = [vp, i]
        L.libusb_clear_halt.argtypes = [vp, ctypes.c_ubyte]
        L.libusb_bulk_transfer.argtypes = [vp, ctypes.c_ubyte, u8p, i, ctypes.POINTER(i), ctypes.c_uint]
        _lib = L
    return _lib


def _check(rc, what):
    if rc < 0:
        raise USBError(f"{what}: {libusb_error(rc)}", rc)
    return rc


class BulkDevice:
    """Dispositivo USB com um par de endpoints bulk."""

    def __init__(self, vid, pid, ep_out, ep_in, interface=0):
        L = lib()
        self.ctx = ctypes.c_void_p()
        _check(L.libusb_init(ctypes.byref(self.ctx)), "libusb_init")
        self.h = L.libusb_open_device_with_vid_pid(self.ctx, vid, pid)
        if not self.h:
            L.libusb_exit(self.ctx)
            hint = (_("conectado? no Windows o CH341A precisa do driver WinUSB (rode driver\\zadig.exe, na pasta do "
                      "programa); o driver CH341PAR da WCH não funciona com libusb") if IS_WINDOWS
                    else _("conectado? permissão? (regra udev 99-ch341a.rules)"))
            raise USBError(_("dispositivo {vid:04x}:{pid:04x} não encontrado ({hint})").format(vid=vid, pid=pid, hint=hint),
                           -5)
        L.libusb_set_auto_detach_kernel_driver(self.h, 1)
        try:
            _check(L.libusb_claim_interface(self.h, interface), "claim_interface")
        except USBError:
            L.libusb_close(self.h)
            L.libusb_exit(self.ctx)
            raise
        self.interface = interface
        self.ep_out, self.ep_in = ep_out, ep_in

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def clear_halt(self):
        """Limpa stall (-9) nos dois endpoints sem reabrir o dispositivo."""
        for ep in (self.ep_out, self.ep_in):
            lib().libusb_clear_halt(self.h, ep)

    def drain(self, timeout=30, limit=4096):
        """Descarta respostas antigas presas no EP IN.

        Se um processo anterior morreu no meio de uma transferência, o CH341
        fica com respostas não lidas e passa a recusar novos comandos
        (bulk OUT: timeout). Ler até esvaziar destrava.
        """
        self.clear_halt()
        n = 0
        buf = (ctypes.c_ubyte * 64)()
        done = ctypes.c_int()
        while n < limit:
            rc = lib().libusb_bulk_transfer(self.h, self.ep_in, buf, 64, ctypes.byref(done), timeout)
            if rc < 0 or done.value == 0:
                break
            n += done.value
        return n

    def write(self, data: bytes, timeout=2000):
        if not data:
            return
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        done = ctypes.c_int()
        _check(lib().libusb_bulk_transfer(self.h, self.ep_out, buf, len(data), ctypes.byref(done), timeout),
               "bulk OUT")
        if done.value != len(data):
            raise USBError(_("bulk OUT incompleto ({done}/{total})").format(done=done.value, total=len(data)))

    def read(self, size, timeout=2000) -> bytes:
        buf = (ctypes.c_ubyte * size)()
        done = ctypes.c_int()
        _check(lib().libusb_bulk_transfer(self.h, self.ep_in, buf, size, ctypes.byref(done), timeout),
               "bulk IN")
        return bytes(buf[:done.value])

    def close(self):
        if self.h:
            L = lib()
            L.libusb_release_interface(self.h, self.interface)
            L.libusb_close(self.h)
            L.libusb_exit(self.ctx)
            self.h = None
