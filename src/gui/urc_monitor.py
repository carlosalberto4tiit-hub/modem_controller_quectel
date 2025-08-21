# src/gui/urc_monitor.py
import threading
import time
import re
import serial

from src.utils.threading_utils import gui_update_event # Importação AGORA absoluta, garantida.

class UrcMonitor:
    """
    Monitora a porta serial do modem em uma thread separada para Unsolicited Result Codes (URCs).
    Envia eventos para a GUI quando URCs são detectados.
    """

    def __init__(self, window, serial_port_lock):
        """
        Inicializa o monitor de URCs.
        :param window: A janela PySimpleGUI para enviar eventos.
        :param serial_port_lock: Um threading.Lock para sincronizar o acesso à porta serial.
        """
        self.window = window
        self.serial_port_lock = serial_port_lock
        self._stop_event = threading.Event()
        self._monitor_thread = None
        self.is_monitoring = False
        self.modem_controller = None 
        print("UrcMonitor inicializado.")

        # URCs esperados e seus eventos de GUI correspondentes
        self.urc_patterns = {
            r"RING": '-URC_RING-',                              
            r"\+CMTI:\s*\"(\w+)\",(\d+)": '-URC_SMS_RECEIVED-', 
            r"\+CMT:\s*\"([^\"]+)\",\"([^\"]*)\",\"([^\"]+)\"[\s\S]*?(.*)": '-URC_SMS_DIRECT-', 
            r"\+QSIMSTAT:\s*(\d+),(\d+)": '-URC_SIM_STATUS-',   
            r"\+CSQ:\s*(\d+),(\d+)": '-URC_SIGNAL_QUALITY_CHANGE-', 
            r"\+CREG:\s*(\d+),(\d+)": '-URC_NETWORK_REG_CHANGE-', 
            r"\+CREG:\s*(\d+),(\d+),\"?([0-9A-F]*)?\"?,\"?([0-9A-F]*)?\"?,?(\d*)": '-URC_NETWORK_REG_EXT_CHANGE-', 
        }
    
    def start_monitoring(self, modem_controller_instance):
        """
        Inicia a thread de monitoramento de URCs.
        :param modem_controller_instance: A instância ativa de ModemController.
        """
        if self.is_monitoring:
            print("Monitoramento de URCs já está ativo.")
            return

        self.modem_controller = modem_controller_instance 
        self._stop_event.clear()
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()
        self.is_monitoring = True
        print("Monitoramento de URCs iniciado.")

    def stop_monitoring(self):
        """
        Para a thread de monitoramento de URCs.
        """
        if self.is_monitoring and self._monitor_thread:
            print("Solicitando parada do monitoramento de URCs...")
            self._stop_event.set()
            time.sleep(0.1) 

            self._monitor_thread = None
            self.is_monitoring = False
            self.modem_controller = None 
            print("Monitoramento de URCs parado.")
        elif not self.is_monitoring:
            print("Monitoramento de URCs já está parado.")
        else: # is_monitoring is True but _monitor_thread is None - state inconsistency
            print("Estado inconsistente do URC Monitor. Forçando reset.")
            self._monitor_thread = None
            self.is_monitoring = False
            self.modem_controller = None

    def _monitor_loop(self):
        """
        Loop principal da thread de monitoramento. Lê a porta serial continuamente.
        """
        print("Thread de monitoramento de URCs: Iniciando loop de leitura.")
        while not self._stop_event.is_set():
            if not (self.modem_controller and \
                    hasattr(self.modem_controller, 'serial_port') and \
                    self.modem_controller.serial_port and \
                    self.modem_controller.serial_port.is_open):
                time.sleep(0.5) 
                continue 

            try:
                lock_acquired = self.serial_port_lock.acquire(timeout=0.05) 
                if lock_acquired:
                    try:
                        if self.modem_controller.serial_port.in_waiting > 0:
                            line = self.modem_controller.serial_port.readline().decode('utf-8', errors='ignore').strip()
                            if line:
                                self._process_urc_line(line)
                    finally:
                        self.serial_port_lock.release()
                else:
                    time.sleep(0.05)

            except serial.SerialException as e:
                print(f"Erro serial na thread URC Monitor: {e}. Sinalizando parada.")
                self._stop_event.set() 
            except Exception as e:
                print(f"Erro inesperado na thread URC Monitor: {e}. Sinalizando parada.")
                self._stop_event.set() 
        print("Thread de monitoramento de URCs: Loop de leitura encerrado.")
