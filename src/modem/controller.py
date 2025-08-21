import serial
import time
import threading
import re
import datetime
import PySimpleGUI as sg 

# Importações de módulos internos do projeto
from src.modem.at_commands import AT_COMMANDS
from src.utils.threading_utils import gui_update_event 
from src.logger.logger import setup_logger

# Configura o logger para este módulo
logger = setup_logger(__name__)

class ModemController:
    """
    Gerencia a comunicação serial com o modem Quectel, enviando comandos AT
    e processando as respostas.
    """
    def __init__(self, port=None, baudrate=115200, timeout=1):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.serial_port = None
        self.response_buffer = "" # Buffer para armazenar respostas parciais
        self.urc_callback = None # Callback para URCs
        self.response_event = threading.Event() # Evento para sinalizar nova resposta
        self.current_response = "" # Armazena a resposta completa do último comando
        self.response_lock = threading.Lock() # Lock para proteger o acesso a current_response
        self._read_thread = None
        self._stop_read_thread = threading.Event()
        logger.debug(f"ModemController: __init__ para porta {port}, baudrate {baudrate}, timeout {timeout}")

    def connect_modem(self):
        """
        Tenta conectar ao modem via porta serial com logs extremamente detalhados.
        """
        if self.serial_port and self.serial_port.is_open:
            logger.info(f"ConnectModem: Já conectado à porta {self.port}.")
            return True

        logger.info(f"ConnectModem: Iniciando tentativa de conexão para porta {self.port}...")
        try:
            # Etapa de limpeza: Tenta fechar qualquer resquício de porta
            if self.serial_port:
                if self.serial_port.is_open:
                    logger.debug("ConnectModem: Porta serial estava aberta, tentando fechar antes de reabrir.")
                    self.serial_port.close()
                self.serial_port = None # Limpa a referência antiga
                logger.debug("ConnectModem: Referência de serial_port antiga limpa.")

            time.sleep(0.1) # Pequena pausa para garantir que a porta esteja livre após a limpeza

            logger.debug(f"ConnectModem: Chamando serial.Serial() com port={self.port}, baudrate={self.baudrate}, timeout={self.timeout}, rtscts=False, dsrdtr=False, xonxoff=False.")
            self.serial_port = serial.Serial(
                self.port,
                self.baudrate,
                timeout=self.timeout,
                write_timeout=self.timeout,
                rtscts=False, # Desabilita Request To Send / Clear To Send hardware flow control
                dsrdtr=False, # Desabilita Data Set Ready / Data Terminal Ready hardware flow control
                xonxoff=False # Desabilita software flow control
            )
            logger.debug("ConnectModem: serial.Serial() constructor executado.")

            time.sleep(0.5) # Pausa para estabilização após abertura

            if self.serial_port.is_open:
                logger.debug(f"ConnectModem: Porta {self.port} confirmada como ABERTA. Tentando configurar DTR/RTS.")
                # Tenta forçar DTR/RTS para um estado conhecido (por vezes é necessário para modems)
                try:
                    self.serial_port.setDTR(True) # Data Terminal Ready
                    self.serial_port.setRTS(True) # Request To Send
                    time.sleep(0.1) 
                    self.serial_port.setDTR(False)
                    self.serial_port.setRTS(False)
                    logger.debug("ConnectModem: DTR/RTS forçados para estado conhecido.")
                except Exception as e:
                    logger.warning(f"ConnectModem: Não foi possível forçar DTR/RTS: {e}")

                logger.info(f"ConnectModem: Porta {self.port} aberta com sucesso. Realizando teste ATI para identificação do modem.")
                
                # Envia ATI e espera a resposta, crucial para o Auto-Discovery
                test_ati_response = self._send_ati_for_discovery()
                
                if test_ati_response and "Quectel" in test_ati_response and "OK" in test_ati_response:
                    logger.info(f"ConnectModem: Modem Quectel identificado na porta {self.port}. Conexão bem-sucedida.")
                    self._start_read_thread() # Inicia a thread de leitura APENAS se o ATI for bem-sucedido.
                    return True
                else:
                    logger.warning(f"ConnectModem: Porta {self.port} aberta, mas modem Quectel NÃO RESPONDEU ATI adequadamente. Resposta: {repr(test_ati_response)}. Fechando porta.")
                    self.disconnect_modem()
                    return False
            else:
                logger.error(f"ConnectModem: FALHA na abertura da porta {self.port}. self.serial_port.is_open é False após o construtor Serial().")
                self.serial_port = None 
                return False
        except serial.SerialException as e:
            logger.error(f"ConnectModem: ERRO CRÍTICO (SerialException) ao abrir/conectar {self.port}: {e}. Verifique se a porta está em uso, desconecte/reconecte o modem ou reinicie o PC. Traceback:", exc_info=True)
            self.serial_port = None
            return False
        except Exception as e:
            logger.error(f"ConnectModem: ERRO INESPERADO ao conectar à porta {self.port}: {e}", exc_info=True) # exc_info=True para traceback completo
            self.serial_port = None
            return False

    def _send_ati_for_discovery(self):
        """
        Envia ATI para testar o modem durante o auto-discovery.
        Usa uma leitura bloqueante direta para este teste específico.
        """
        logger.debug("_send_ati_for_discovery: Enviando ATI...")
        if not self.serial_port or not self.serial_port.is_open:
            logger.warning("_send_ati_for_discovery: Porta não está aberta para enviar ATI.")
            return None

        try:
            self.serial_port.write(b'ATI\r\n')
            logger.debug("_send_ati_for_discovery: 'ATI\\r\\n' enviado. Limpando buffer de entrada.")
            self.serial_port.flushInput() # Limpa o buffer de entrada antes de ler
            response_lines = []
            start_time = time.time()
            
            while time.time() - start_time < 2: # Timeout curto para ATI
                if self.serial_port.in_waiting > 0:
                    line_bytes = self.serial_port.readline()
                    line = line_bytes.decode('utf-8', errors='ignore').strip()
                    if line:
                        response_lines.append(line)
                        logger.debug(f"_send_ati_for_discovery: Linha lida: {repr(line)}")
                        if "OK" in line or "ERROR" in line: # Encerra leitura ao ver OK/ERROR
                            logger.debug(f"_send_ati_for_discovery: 'OK' ou 'ERROR' detectado, encerrando leitura.")
                            break
                time.sleep(0.01)
            full_response = "\n".join(response_lines)
            logger.debug(f"_send_ati_for_discovery: Resposta ATI completa: {repr(full_response)}")
            return full_response
        except Exception as e:
            logger.warning(f"_send_ati_for_discovery: Erro durante teste ATI para discovery: {e}", exc_info=True)
            return None

    def disconnect_modem(self):
        """
        Desconecta do modem, fechando a porta serial.
        """
        logger.info(f"DisconnectModem: Iniciando desconexão da porta {self.port}.")
        if self.serial_port and self.serial_port.is_open:
            logger.debug("DisconnectModem: Sinalizando para a thread de leitura parar.")
            self._stop_read_thread.set() # Sinaliza para a thread parar
            if self._read_thread and self._read_thread.is_alive():
                logger.debug("DisconnectModem: Aguardando thread de leitura terminar.")
                self._read_thread.join(timeout=2) # Espera a thread terminar
                if self._read_thread.is_alive():
                    logger.warning("DisconnectModem: Thread de leitura não terminou a tempo durante a desconexão.")
            
            try:
                self.serial_port.close()
                logger.info(f"DisconnectModem: Desconectado da porta {self.port}.")
                return True
            except Exception as e:
                logger.error(f"DisconnectModem: Erro ao fechar a porta serial {self.port}: {e}", exc_info=True)
                return False
            finally:
                self.serial_port = None # Garante que a referência é nula
        else:
            logger.info("DisconnectModem: Modem já desconectado ou porta não estava aberta.")
        return False

    def _start_read_thread(self):
        """Inicia a thread para leitura contínua da porta serial."""
        logger.debug("_start_read_thread: Limpando stop_event e iniciando thread.")
        self._stop_read_thread.clear()
        self._read_thread = threading.Thread(target=self._read_serial_data, daemon=True)
        self._read_thread.start()
        logger.debug("Thread de leitura serial iniciada.")

    def _read_serial_data(self):
        """
        Lê dados da porta serial continuamente e processa URCs e respostas.
        """
        logger.debug("_read_serial_data: Thread de leitura serial ativa.")
        while not self._stop_read_thread.is_set():
            try:
                if self.serial_port and self.serial_port.is_open:
                    if self.serial_port.in_waiting > 0:
                        data = self.serial_port.read(self.serial_port.in_waiting).decode('utf-8', errors='ignore')
                        self.response_buffer += data
                        logger.debug(f"_read_serial_data: Dados brutos recebidos: {repr(data)}")
                        
                        # Processa o buffer para URCs e respostas de comandos
                        self._process_buffer()
                time.sleep(0.01) # Pequena pausa para evitar busy-waiting
            except serial.SerialException as e:
                logger.error(f"_read_serial_data: Erro de leitura serial na thread: {e}", exc_info=True)
                break
            except Exception as e:
                logger.error(f"_read_serial_data: Erro inesperado na thread de leitura: {e}", exc_info=True)
                break
        logger.debug("Thread de leitura serial encerrada.")


    def _process_buffer(self):
        """
        Processa o buffer de resposta, separando URCs de respostas de comandos.
        """
        # Regex para URCs conhecidos
        urc_patterns = {
            # Exemplo: +CMT: "+8615012345678","","13/03/18,17:07:21+32"
            "CMT": r'\+CMT:\s*"(?P<number>[^"]*)","(?P<alpha>[^"]*)","(?P<timestamp>[^"]*)"\r\n(?P<message>[\s\S]*?)(?=\r\n(OK|ERROR|\+CMT:|\+CMTI:|\+QIND:|\+CPIN:|\+QSIMSTAT:|\+CSQ:|\+CREG:|\+CGREG:|\+CEREG:|$))',
            "CMTI": r'\+CMTI:\s*"(?P<mem>[^"]*)",(?P<index>\d+)',
            "RING": r'RING',
            "QIND": r'\+QIND:\s*"(?P<indication>[^"]*)"(?:,\s*(?P<value>[^"]*))?',
            "CPIN": r'\+CPIN:\s*"(?P<status>[^"]*)"',
            "QSIMSTAT": r'\+QSIMSTAT:\s*(?P<enable_stat>\d),(?P<inserted_stat>\d)',
            "CSQ": r'\+CSQ:\s*(?P<rssi>\d+),(?P<ber>\d+)',
            "CREG": r'\+CREG:\s*(?P<n>\d),(?P<stat>\d)(?:,"(?P<lac>[0-9A-F]+)","(?P<ci>[0-9A-F]+)",(?P<act>\d+))?', # Inclui campos estendidos
            "CGREG": r'\+CGREG:\s*(?P<n>\d),(?P<stat>\d)(?:,"(?P<lac>[0-9A-F]+)","(?P<ci>[0-9A-F]+)",(?P<act>\d+))?', # Inclui campos estendidos
            "CEREG": r'\+CEREG:\s*(?P<n>\d),(?P<stat>\d)(?:,"(?P<tac>[0-9A-F]+)","(?P<ci>[0-9A-F]+)",(?P<act>\d+)(?:,(?P<cause_type>\d+),(?P<reject_cause>\d+))?)?', # Inclui campos estendidos
            # Adicione outros URCs conforme necessário
        }

        # Primeiro, tenta encontrar e remover URCs do buffer
        for urc_name, pattern in urc_patterns.items():
            match = re.search(pattern, self.response_buffer, re.DOTALL)
            if match:
                logger.info(f"_process_buffer: URC '{urc_name}' detectado: {match.group(0).strip()}")
                
                # Extrai os grupos nomeados do regex
                payload = tuple(match.group(name) for name in match.groupdict() if match.group(name) is not None)

                # Se for CMT, a mensagem é um grupo especial
                if urc_name == "CMT":
                    message_content = match.group('message').strip()
                    payload = (match.group('number'), match.group('alpha'), match.group('timestamp'), message_content)

                # Remove o URC do buffer
                self.response_buffer = self.response_buffer[:match.start()] + self.response_buffer[match.end():]
                
                # Envia o URC para a GUI
                if self.urc_callback:
                    logger.debug(f"_process_buffer: Enviando URC '{urc_name}' para a GUI com payload: {payload}")
                    self.urc_callback(f"-URC_{urc_name.replace('+', '').replace(':', '').replace(' ', '_').upper()}-", payload)
                
                # Reinicia o processamento do buffer, caso haja mais URCs ou a resposta do comando
                self._process_buffer() 
                return

        # Se não encontrou URCs, verifica se há uma resposta completa de comando
        if "\r\nOK\r\n" in self.response_buffer or "\r\nERROR\r\n" in self.response_buffer:
            with self.response_lock:
                # Encontra o final da resposta (OK ou ERROR)
                ok_index = self.response_buffer.find("\r\nOK\r\n")
                error_index = self.response_buffer.find("\r\nERROR\r\n")

                if ok_index != -1 and (error_index == -1 or ok_index < error_index):
                    end_index = ok_index + len("\r\nOK\r\n")
                elif error_index != -1 and (ok_index == -1 or error_index < ok_index):
                    end_index = error_index + len("\r\nERROR\r\n")
                else:
                    logger.debug("_process_buffer: Nenhuma resposta completa de comando ainda no buffer.")
                    return # Nenhuma resposta completa ainda

                self.current_response = self.response_buffer[:end_index].strip()
                self.response_buffer = self.response_buffer[end_index:] # Remove a resposta processada do buffer
                self.response_event.set() # Sinaliza que uma resposta completa está disponível
                logger.debug(f"_process_buffer: Resposta completa de comando processada: {repr(self.current_response)}")


    def send_at_command(self, command, expected_response="OK", timeout=5):
        """
        Envia um comando AT para o modem e espera por uma resposta específica.
        :param command: O comando AT a ser enviado (ex: "AT+CSQ").
        :param expected_response: A string esperada na resposta para considerar sucesso.
        :param timeout: Tempo limite em segundos para esperar pela resposta.
        :return: A resposta completa do modem ou None se houver timeout/erro.
        """
        logger.debug(f"SendAtCommand: Preparando para enviar comando: {command}")
        if not self.serial_port or not self.serial_port.is_open:
            logger.error("SendAtCommand: Porta serial não está aberta. Não é possível enviar comando.")
            return None

        full_command = command + '\r\n'
        logger.debug(f"SendAtCommand: Enviando: {repr(full_command)}")
        try:
            # Garante que o buffer de resposta está limpo antes de enviar um novo comando
            # E que o evento de resposta esteja limpo
            with self.response_lock:
                self.response_buffer = "" 
                self.current_response = ""
            self.response_event.clear() 

            self.serial_port.write(full_command.encode('utf-8'))
            logger.debug("SendAtCommand: Comando gravado na porta serial. Esperando resposta.")
            
            start_time = time.time()
            while (time.time() - start_time) < timeout:
                if self.response_event.wait(0.1): # Espera pelo evento com um pequeno timeout
                    with self.response_lock:
                        response = self.current_response
                        self.current_response = "" # Limpa a resposta para o próximo comando
                    
                    logger.debug(f"SendAtCommand: Resposta final recebida: {repr(response)}")
                    if expected_response in response:
                        logger.info(f"SendAtCommand: Comando '{command}' bem-sucedido. Resposta: {response.strip()}")
                        return response.strip()
                    elif "ERROR" in response:
                        logger.warning(f"SendAtCommand: Comando '{command}' resultou em ERRO. Resposta: {response.strip()}")
                        return response.strip()
                    
                    # Se não for a resposta esperada nem ERROR, e não houver mais dados no buffer,
                    # pode ser que um URC tenha consumido a resposta ou algo inesperado.
                    # Limpa o evento para esperar a próxima parte ou URC se o loop continuar.
                    self.response_event.clear() 
            
            logger.warning(f"SendAtCommand: Timeout ({timeout}s) ao esperar resposta para o comando: {command}. Buffer final: {repr(self.response_buffer)}")
            return None

        except serial.SerialException as e:
            logger.error(f"SendAtCommand: Erro serial ao enviar comando '{command}': {e}", exc_info=True)
            return None
        except Exception as e:
            logger.error(f"SendAtCommand: Erro inesperado ao enviar comando '{command}': {e}", exc_info=True)
            return None

    def set_urc_callback(self, callback):
        """Define a função de callback para URCs."""
        self.urc_callback = callback
        logger.debug("URC callback definido.")

    # --- Comandos AT Abstratos ---

    def _send_at_command_and_parse(self, command_name, *args, expected_response="OK", timeout=5):
        """
        Envia um comando AT pré-definido e tenta parsear a resposta.
        :param command_name: Nome do comando no dicionário AT_COMMANDS.
        :param args: Argumentos para formatar o comando.
        :param expected_response: String esperada para sucesso.
        :param timeout: Timeout para a resposta.
        :return: Tupla (sucesso, dados_parseados)
        """
        logger.debug(f"_send_at_command_and_parse: Executando comando abstrato: {command_name} com args: {args}")
        cmd_template = AT_COMMANDS.get(command_name)
        if not cmd_template:
            logger.error(f"_send_at_command_and_parse: Comando '{command_name}' não encontrado no dicionário AT_COMMANDS.")
            return False, None

        try:
            command = cmd_template["command"].format(*args)
        except IndexError:
            logger.error(f"_send_at_command_and_parse: Número incorreto de argumentos para o comando '{command_name}'. Esperado: {cmd_template['command'].count('{')}, Recebido: {len(args)}")
            return False, None

        response = self.send_at_command(command, expected_response=expected_response, timeout=timeout)
        if response and expected_response in response:
            if "parser" in cmd_template and callable(cmd_template["parser"]):
                parsed_data = cmd_template["parser"](response)
                logger.debug(f"_send_at_command_and_parse: Comando '{command_name}' parseado com sucesso. Dados: {parsed_data}")
                return True, parsed_data
            logger.debug(f"_send_at_command_and_parse: Comando '{command_name}' bem-sucedido (sem parser).")
            return True, response # Retorna a resposta bruta se não houver parser
        logger.debug(f"_send_at_command_and_parse: Comando '{command_name}' falhou ou resposta inesperada. Resposta bruta: {response}")
        return False, response # Retorna a resposta bruta em caso de falha

    # --- Métodos de Controle Básico ---

    def power_off(self):
        """Desliga o modem."""
        logger.info("PowerOff: Enviando comando de desligamento.")
        success, _ = self._send_at_command_and_parse("POWER_OFF", expected_response="POWERED DOWN", timeout=70) # Timeout maior
        if success:
            logger.info("PowerOff: Modem desligado com sucesso. Aguardando estabilização e desconectando serial.")
            time.sleep(3) 
            self.disconnect_modem() 
        else:
            logger.error("PowerOff: Falha ao desligar o modem.")
        return success

    def reboot(self):
        """Reinicia o modem."""
        logger.info("Reboot: Enviando comando de reinício.")
        success, response = self._send_at_command_and_parse("REBOOT", expected_response="OK", timeout=30)
        if success:
            logger.info("Reboot: Modem reiniciado com sucesso. Reconectando serial...")
            time.sleep(5) # Dar um tempo para o modem reiniciar completamente
            # A reconexão é geralmente tratada pela camada superior (common_handlers/app_main)
            # ou na próxima tentativa de comando.
        else:
            logger.error(f"Reboot: Falha ao reiniciar o modem. Resposta: {response}")
        return success

    def factory_reset(self):
        """Restaura as configurações de fábrica do modem."""
        logger.info("FactoryReset: Enviando comando de reset de fábrica.")
        return self._send_at_command_and_parse("FACTORY_RESET", expected_response="OK")

    def set_urc_output_port(self, port):
        """Define a porta de saída para URCs (Unsolicited Result Codes)."""
        logger.info(f"SetUrcOutputPort: Definindo porta URC para '{port}'.")
        return self._send_at_command_and_parse("SET_URC_OUTPUT_PORT", port, expected_response="OK")

    def get_urc_output_port(self):
        """Lê a porta de saída de URCs."""
        logger.info("GetUrcOutputPort: Lendo porta de saída URC.")
        return self._send_at_command_and_parse("GET_URC_OUTPUT_PORT", expected_response="+QURCCFG")

    # --- Métodos de Informação e Status ---

    def get_product_info(self):
        """Obtém informações de identificação do produto (ATI)."""
        logger.info("GetProductInfo: Obtendo informações do produto.")
        success, response = self._send_at_command_and_parse("PRODUCT_INFO", expected_response="Quectel")
        if success and response:
            # Retorna as linhas relevantes, excluindo "OK"
            return "\n".join([line for line in response.split('\n') if line and line != 'OK'])
        return "N/A"

    def get_imei(self):
        """Obtém o IMEI do modem."""
        logger.info("GetIMEI: Obtendo IMEI.")
        success, response = self._send_at_command_and_parse("GET_IMEI", expected_response="OK")
        if success and response:
            lines = response.split('\n')
            imei_line = next((line for line in lines if line.strip().isdigit() and 14 <= len(line.strip()) <= 16), None)
            return imei_line.strip() if imei_line else "N/A"
        return "N/A"

    def get_imsi(self):
        """Obtém o IMSI do SIM."""
        logger.info("GetIMSI: Obtendo IMSI.")
        success, response = self._send_at_command_and_parse("GET_IMSI", expected_response="OK")
        if success and response:
            lines = response.split('\n')
            imsi_line = next((line for line in lines if line.strip().isdigit() and len(line.strip()) >= 14), None)
            return imsi_line.strip() if imsi_line else "N/A"
        return "N/A"

    def get_iccid(self):
        """Obtém o ICCID do SIM."""
        logger.info("GetICCID: Obtendo ICCID.")
        success, response = self._send_at_command_and_parse("GET_ICCID", expected_response="+QCCID")
        if success and response:
            match = re.search(r'\+QCCID:\s*(\d+)', response)
            return match.group(1) if match else "N/A"
        return "N/A"
    
    def get_sim_status(self):
        """Obtém o status de inserção do cartão SIM."""
        logger.info("GetSimStatus: Obtendo status do SIM.")
        success, response = self._send_at_command_and_parse("GET_SIM_STATUS", expected_response="+QSIMSTAT")
        if success and response:
            match = re.search(r'\+QSIMSTAT:\s*(\d+),(\d+)', response)
            if match:
                enable_status = int(match.group(1)) 
                inserted_status = int(match.group(2)) 

                enable_desc = {0: "Relatório Desabilitado", 1: "Relatório Habilitado"}.get(enable_status, "Desconhecido")
                inserted_desc = {0: "Removido", 1: "Inserido", 2: "Desconhecido (Pré-inicialização)"}.get(inserted_status, "Desconhecido")
                return f"Status Relatório: {enable_desc}, SIM: {inserted_desc}"
            return "N/A"
        return "N/A"

    def get_battery_status(self):
        """Obtém status de carga e nível da bateria."""
        logger.info("GetBatteryStatus: Obtendo status da bateria.")
        success, response = self._send_at_command_and_parse("GET_BATTERY_STATUS", expected_response="+CBC")
        if success and response:
            match = re.search(r'\+CBC:\s*(\d+),(\d+),(\d+)', response)
            if match:
                bcs = int(match.group(1)) 
                bcl = int(match.group(2)) 
                voltage = int(match.group(3)) 
                bcs_desc = {0: "Não carregando", 1: "Carregando", 2: "Carga finalizada"}.get(bcs, "Desconhecido")
                return f"Status Carga: {bcs_desc}, Nível: {bcl}%, Voltagem: {voltage}mV"
            return "N/A"
        return "N/A"

    def get_clock(self):
        """Obtém a hora e data do relógio interno do modem."""
        logger.info("GetClock: Obtendo hora e data do modem.")
        success, response = self._send_at_command_and_parse("GET_CLOCK", expected_response="+CCLK")
        if success and response:
            match = re.search(r'\+CCLK:\s*"([^"]+)"', response)
            return match.group(1) if match else "N/A"
        return "N/A"

    def get_adc_value(self, channel):
        """Lê o valor de voltagem de um canal ADC."""
        logger.info(f"GetADCValue: Lendo valor do ADC no canal {channel}.")
        success, response = self._send_at_command_and_parse("GET_ADC_VALUE", channel, expected_response="+QADC")
        if success and response:
            match = re.search(r'\+QADC:\s*(\d+),(\d+)', response)
            if match:
                status = int(match.group(1)) 
                value = int(match.group(2)) 
                if status == 1:
                    return f"Canal {channel}: {value}mV (Sucesso)"
                else:
                    return f"Canal {channel}: Falha ao ler ADC (Status: {status})"
            return "N/A"
        return "N/A"

    # --- Métodos de Rede e APN ---

    def get_signal_quality(self):
        """Obtém a qualidade do sinal (RSSI e BER)."""
        logger.info("GetSignalQuality: Obtendo qualidade do sinal.")
        success, response = self._send_at_command_and_parse("GET_SIGNAL_QUALITY", expected_response="+CSQ")
        if success and response:
            match = re.search(r'\+CSQ:\s*(\d+),(\d+)', response)
            if match:
                rssi = int(match.group(1)) 
                ber = int(match.group(2)) 
                rssi_dbm = "N/A"
                if 0 <= rssi <= 30: rssi_dbm = -113 + (rssi * 2)
                elif rssi == 31: rssi_dbm = -51 
                elif 100 <= rssi <= 190: rssi_dbm = -116 + rssi
                elif rssi == 191: rssi_dbm = -25 
                else: pass # 99 ou 199

                ber_info = f"{ber} (Valores RXQUAL conforme 3GPP TS 45.008)"
                if ber == 99: ber_info = "Não conhecido ou não detectável"

                return f"RSSI: {rssi} ({rssi_dbm} dBm), BER: {ber_info}"
            return "N/A"
        return "N/A"

    def get_network_info(self):
        """Consulta informações da rede (tecnologia, operador, banda)."""
        logger.info("GetNetworkInfo: Obtendo informações da rede.")
        success, response = self._send_at_command_and_parse("GET_NETWORK_INFO", expected_response="+QNWINFO")
        if success and response:
            match = re.search(r'\+QNWINFO:\s*"([^"]*)",\s*([^,]+),\s*"([^"]*)",(\d+)', response)
            if match:
                act, oper, band, channel = match.groups()
                return f"Tecnologia: {act}, Operador (MCCMNC): {oper}, Banda: {band}, Canal: {channel}"
            return "N/A"
        return "N/A"

    def get_network_registration_status(self):
        """Obtém o status de registro na rede."""
        logger.info("GetNetworkRegistrationStatus: Obtendo status de registro na rede.")
        success, response = self._send_at_command_and_parse("GET_NETWORK_REGISTRATION_STATUS", expected_response="+CREG")
        if success and response:
            match = re.search(r'\+CREG:\s*(\d+),(\d+)', response)
            if match:
                n, stat = int(match.group(1)), int(match.group(2))
                n_desc = {0: "URC Desabilitado", 1: "URC Habilitado: +CREG: <stat>", 2: "URC Habilitado com info de localização: +CREG: <stat>[,<lac>,<ci>[,<Act>]]"}.get(n, "Desconhecido")
                stat_desc = {0: "Não registrado, ME não buscando", 1: "Registrado, rede de origem", 2: "Não registrado, ME buscando", 3: "Registro negado", 4: "Desconhecido", 5: "Registrado, roaming"}.get(stat, "Desconhecido")
                full_status = f"Modo URC: {n_desc}, Status Registro: {stat_desc}"
                if n == 2:
                    full_match = re.search(r'\+CREG:\s*\d+,\s*\d+,"?([0-9A-F]*)?"?,?"?([0-9A-F]*)?"?,?(\d*)', response)
                    if full_match:
                        lac, ci, act_code = full_match.groups()
                        act_desc = { "0": "GSM", "2": "UTRAN", "3": "GSM W/EGPRS", "4": "UTRAN W/HSDPA", "5": "UTRAN W/HSUPA", "6": "UTRAN W/HSDPA and HSUPA", "7": "E-UTRAN" }.get(act_code, "N/A")
                        full_status += f", LAC: {lac if lac else 'N/A'}, Cell ID: {ci if ci else 'N/A'}, Tecnologia de Acesso: {act_desc}"
                return full_status
            return "N/A"
        return "N/A"

    def define_apn(self, cid, pdp_type, apn, pdp_addr="", data_comp=0, head_comp=0):
        """Define os parâmetros do contexto PDP (APN)."""
        logger.info(f"DefineAPN: Definindo APN {apn} para CID {cid}.")
        return self._send_at_command_and_parse("DEFINE_APN", cid, pdp_type, apn, pdp_addr, data_comp, head_comp, expected_response="OK")

    def activate_pdp_context(self, cid):
        """Ativa o contexto PDP."""
        logger.info(f"ActivatePDPContext: Ativando PDP CID {cid}.")
        return self._send_at_command_and_parse("ACTIVATE_PDP_CONTEXT", cid, expected_response="OK", timeout=150)

    def deactivate_pdp_context(self, cid):
        """Desativa o contexto PDP."""
        logger.info(f"DeactivatePDPContext: Desativando PDP CID {cid}.")
        return self._send_at_command_and_parse("DEACTIVATE_PDP_CONTEXT", cid, expected_response="OK")

    def get_pdp_address(self, cid):
        """Obtém o endereço IP do contexto PDP."""
        logger.info(f"GetPDPAddress: Obtendo endereço PDP para CID {cid}.")
        return self._send_at_command_and_parse("GET_PDP_ADDRESS", cid, expected_response="+CGPADDR")

    def set_network_scan_mode(self, mode, effect=1):
        """Define a preferência de tecnologia de rede (2G/3G/4G)."""
        logger.info(f"SetNetworkScanMode: Definindo modo de varredura para {mode}.")
        return self._send_at_command_and_parse("SET_NETWORK_SCAN_MODE", mode, effect, expected_response="OK")

    def get_network_scan_mode(self):
        """Lê a preferência de tecnologia de rede."""
        logger.info("GetNetworkScanMode: Lendo modo de varredura.")
        return self._send_at_command_and_parse("GET_NETWORK_SCAN_MODE", expected_response="+QCFG")

    def set_roaming_service(self, mode, effect=1):
        """Habilita/Desabilita o serviço de roaming."""
        logger.info(f"SetRoamingService: Definindo serviço de roaming para {mode}.")
        return self._send_at_command_and_parse("SET_ROAMING_SERVICE", mode, effect, expected_response="OK")

    def get_roaming_service(self):
        """Lê a configuração de roaming."""
        logger.info("GetRoamingService: Lendo configuração de roaming.")
        return self._send_at_command_and_parse("GET_ROAMING_SERVICE", expected_response="+QCFG")

    def set_bands(self, gsm_wcdma_band=None, lte_band=None, td_scdma_band=None):
        """Configura as bandas de frequência preferenciais."""
        logger.info(f"SetBands: Definindo bandas GSM/WCDMA:{gsm_wcdma_band}, LTE:{lte_band}, TDS:{td_scdma_band}.")
        return self._send_at_command_and_parse("SET_BANDS", gsm_wcdma_band, lte_band, td_scdma_band, expected_response="OK")

    def get_bands(self):
        """Lê as configurações de banda atuais."""
        logger.info("GetBands: Lendo configurações de banda.")
        return self._send_at_command_and_parse("GET_BANDS", expected_response="+QCFG")

    # --- Métodos de Serviço de Mensagens (SMS) ---

    def send_sms(self, number, message):
        """Envia um SMS para o número especificado."""
        logger.info(f"SendSMS: Enviando SMS para {number}.")
        # Para SMS, precisamos de um tratamento especial para o prompt '>'
        success, response = self._send_at_command_and_parse("SEND_SMS_INIT", number, expected_response=">", timeout=10) # Espera pelo prompt
        if success and ">" in response:
            sms_data = message + '\x1A' # Adiciona CTRL+Z
            sms_success, sms_response = self._send_at_command_and_parse("SEND_SMS_CONTENT", sms_data, expected_response="OK", timeout=30)
            if sms_success:
                match = re.search(r'\+CMGS:\s*(\d+)', sms_response)
                if match:
                    logger.info(f"SendSMS: SMS enviado com sucesso. ID da mensagem: {match.group(1)}")
                    return True, f"SMS enviado. ID: {match.group(1)}"
                else:
                    logger.info(f"SendSMS: SMS enviado, mas ID não encontrado. Resposta: {sms_response}")
                    return True, f"SMS enviado. Resposta: {sms_response}"
            else:
                logger.error(f"SendSMS: Falha ao enviar o conteúdo do SMS ou timeout. Resposta: {sms_response}")
                return False, "Falha ao enviar o conteúdo do SMS."
        else:
            logger.error(f"SendSMS: Falha ao obter prompt '>' para enviar SMS. Resposta: {response}")
            return False, "Falha ao iniciar envio de SMS."

    def read_sms_by_index(self, index):
        """Lê uma mensagem SMS específica pelo índice."""
        logger.info(f"ReadSMSByIndex: Lendo SMS no índice {index}.")
        return self._send_at_command_and_parse("READ_SMS_BY_INDEX", index, expected_response="OK")

    def delete_sms_by_index(self, index):
        """Apaga uma mensagem SMS específica pelo índice."""
        logger.info(f"DeleteSMSByIndex: Apagando SMS no índice {index}.")
        return self._send_at_command_and_parse("DELETE_SMS_BY_INDEX", index, expected_response="OK")

    def read_all_sms(self):
        """Lê todas as mensagens SMS da memória."""
        logger.info("ReadAllSMS: Lendo todas as mensagens SMS (simplificado).")
        return self._send_at_command_and_parse("READ_ALL_SMS", expected_response="OK")

    def delete_all_sms(self):
        """Apaga todas as mensagens SMS da memória."""
        logger.info("DeleteAllSMS: Apagando todas as mensagens SMS.")
        return self._send_at_command_and_parse("DELETE_ALL_SMS", expected_response="OK")

    def read_all_sms_messages(self):
        """
        Lê todas as mensagens SMS armazenadas na memória do modem e as retorna formatadas.
        Retorna uma tupla (sucesso, lista_de_mensagens)
        Cada mensagem é um dicionário com chaves como 'index', 'status', 'number', 'timestamp', 'message'.
        """
        logger.info("ReadAllSMSMessages: Lendo todas as mensagens SMS para Inbox/Outbox.")
        success, raw_response = self._send_at_command_and_parse("READ_ALL_SMS_ADVANCED", expected_response="OK", timeout=60)
        
        if not success or not raw_response:
            logger.error(f"ReadAllSMSMessages: Falha ao ler todas as mensagens SMS. Resposta: {raw_response}")
            return False, []

        messages = []
        message_pattern = re.compile(
            r'\+CMGL:\s*(?P<index>\d+),'
            r'\s*"(?P<status>[^"]*)",'
            r'\s*"(?P<number>[^"]*)",'
            r'(?:\s*"(?P<alpha>[^"]*)",)?' 
            r'\s*"(?P<timestamp>[^"]*)"'
            r'(?:,\s*(?P<tooa>[^,]*))?' 
            r'(?:,\s*(?P<toda>[^,]*))?' 
            r'\r\n(?P<message>(?:.|\n)*?)(?=\r\n\+CMGL:|\r\nOK|\r\nERROR|$)',
            re.MULTILINE
        )

        matches = message_pattern.finditer(raw_response)
        
        for match in matches:
            try:
                msg_dict = match.groupdict()
                message_content = msg_dict['message'].strip()
                
                if message_content.endswith("OK"): message_content = message_content[:-2].strip()
                elif message_content.endswith("ERROR"): message_content = message_content[:-5].strip()

                parsed_timestamp = msg_dict['timestamp']
                try:
                    ts_no_zone = parsed_timestamp.split('+')[0]
                    dt_obj = datetime.datetime.strptime(ts_no_zone, "%y/%m/%d,%H:%M:%S")
                    formatted_timestamp = dt_obj.strftime("%Y-%m-%d %H:%M:%S")
                except ValueError:
                    formatted_timestamp = parsed_timestamp 

                messages.append({
                    'index': int(msg_dict['index']),
                    'status': msg_dict['status'],
                    'number': msg_dict['number'],
                    'timestamp': formatted_timestamp,
                    'message': message_content
                })
            except Exception as e:
                logger.error(f"ReadAllSMSMessages: Erro ao parsear mensagem SMS: {match.group(0)} - Erro: {e}", exc_info=True)
                continue 

        logger.info(f"ReadAllSMSMessages: Total de {len(messages)} mensagens parseadas.")
        return True, messages


    # --- Métodos de Serviço de Chamadas ---

    def dial_call(self, number):
        """Faz uma chamada de voz."""
        logger.info(f"DialCall: Discando para {number}.")
        return self._send_at_command_and_parse("DIAL_CALL", number, expected_response="OK", timeout=90)

    def hangup_call(self):
        """Desliga a chamada atual."""
        logger.info("HangupCall: Desligando chamada.")
        return self._send_at_command_and_parse("HANGUP_CALL", expected_response="OK")

    def answer_call(self):
        """Atende uma chamada recebida."""
        logger.info("AnswerCall: Atendendo chamada.")
        return self._send_at_command_and_parse("ANSWER_CALL", expected_response="OK", timeout=90)

    def get_call_status(self):
        """Verifica o status das chamadas ativas."""
        logger.info("GetCallStatus: Verificando status da chamada.")
        return self._send_at_command_and_parse("GET_CALL_STATUS", expected_response="+CLCC")

    # --- Métodos de Controle de Áudio ---

    def set_speaker_volume(self, level):
        """Define o volume do alto-falante (0-5)."""
        logger.info(f"SetSpeakerVolume: Definindo volume do alto-falante para {level}.")
        return self._send_at_command_and_parse("SET_SPEAKER_VOLUME", level, expected_response="OK")

    def mute_microphone(self, mute_on=True):
        """Ativa/desativa o mudo do microfone."""
        mode = 1 if mute_on else 0
        logger.info(f"MuteMicrophone: {'Mutando' if mute_on else 'Desmutando'} microfone.")
        return self._send_at_command_and_parse("MUTE_MICROPHONE", mode, expected_response="OK")

    def set_audio_loop_test(self, enable=True):
        """Ativa/desativa o teste de loopback de áudio."""
        mode = 1 if enable else 0
        logger.info(f"SetAudioLoopTest: {'Ativando' if enable else 'Desativando'} loop de áudio.")
        return self._send_at_command_and_parse("SET_AUDIO_LOOP_TEST", mode, expected_response="OK")

    def set_audio_mode(self, mode):
        """Define o modo de áudio (handset, headset, speaker, UAC)."""
        logger.info(f"SetAudioMode: Definindo modo de áudio para {mode}.")
        return self._send_at_command_and_parse("SET_AUDIO_MODE", mode, expected_response="OK")

    def get_audio_mode(self):
        """Lê o modo de áudio atual."""
        logger.info("GetAudioMode: Lendo modo de áudio.")
        return self._send_at_command_and_parse("GET_AUDIO_MODE", expected_response="+QAUDMOD")

    def set_mic_gains(self, txgain, txdgain=None):
        """Define os ganhos do microfone."""
        logger.info(f"SetMicGains: Definindo ganhos do microfone (TxGain:{txgain}, TxDGain:{txdgain}).")
        if txdgain is not None:
            return self._send_at_command_and_parse("SET_MIC_GAINS_FULL", txgain, txdgain, expected_response="OK")
        else:
            return self._send_at_command_and_parse("SET_MIC_GAINS_TXGAIN_ONLY", txgain, expected_response="OK")

    def get_mic_gains(self):
        """Lê os ganhos do microfone."""
        logger.info("GetMicGains: Lendo ganhos do microfone.")
        return self._send_at_command_and_parse("GET_MIC_GAINS", expected_response="+QMIC")

    def set_rx_gains(self, rxgain):
        """Define os ganhos de downlink (volume de recepção)."""
        logger.info(f"SetRxGains: Definindo ganhos de RX para {rxgain}.")
        return self._send_at_command_and_parse("SET_RX_GAINS", rxgain, expected_response="OK")

    def get_rx_gains(self):
        """Lê os ganhos de downlink."""
        logger.info("GetRxGains: Lendo ganhos de RX.")
        return self._send_at_command_and_parse("GET_RX_GAINS", expected_response="+QRXGAIN")

    def config_dai(self, io_mode, audio_mode, fsync_mode, clock_rate, format_type, sample_rate, num_slots, slot_mapping):
        """Configura a interface de áudio digital (DAI/PCM)."""
        logger.info(f"ConfigDAI: Configurando DAI para I/O {io_mode}.")
        return self._send_at_command_and_parse("CONFIG_DAI", io_mode, audio_mode, fsync_mode, clock_rate, format_type, sample_rate, num_slots, slot_mapping, expected_response="OK")

    # --- Métodos de GPS e USB ---

    def enable_gps(self):
        """Ativa o módulo GPS."""
        logger.info("EnableGPS: Ativando GPS.")
        return self._send_at_command_and_parse("ENABLE_GPS", expected_response="OK")

    def disable_gps(self):
        """Desativa o módulo GPS."""
        logger.info("DisableGPS: Desativando GPS.")
        return self._send_at_command_and_parse("DISABLE_GPS", expected_response="OK")

    def get_gps_location(self):
        """Obtém as coordenadas GPS atuais."""
        logger.info("GetGPSLocation: Obtendo localização GPS.")
        return self._send_at_command_and_parse("GET_GPS_LOCATION", expected_response="+QGPSLOC", timeout=15)

    def set_gps_outport(self, port):
        """Configura a porta de saída NMEA para dados GPS."""
        logger.info(f"SetGPSOutport: Definindo porta de saída GPS NMEA para '{port}'.")
        return self._send_at_command_and_parse("SET_GPS_OUTPORT", port, expected_response="OK")

    def get_gps_outport(self):
        """Lê a porta de saída NMEA do GPS atual."""
        logger.info("GetGPSOutport: Lendo porta de saída GPS NMEA.")
        return self._send_at_command_and_parse("GET_GPS_OUTPORT", expected_response="+QGPSCFG")

    def get_usb_configuration(self):
        """Lê a configuração atual da interface USB (AT+QCFG="USBCFG")."""
        logger.info("GetUSBConfiguration: Lendo configuração USB.")
        return self._send_at_command_and_parse("GET_USBCFG", expected_response="+QCFG")

    def enable_voice_over_usb(self, port):
        """Habilita a transferência de dados PCM via USB (Voice over USB)."""
        logger.info(f"EnableVoiceOverUSB: Habilitando Voice over USB na porta {port}.")
        return self._send_at_command_and_parse("ENABLE_VOICE_OVER_USB", port, expected_response="OK")

    def disable_voice_over_usb(self):
        """Desabilita a transferência de dados PCM via USB."""
        logger.info("DisableVoiceOverUSB: Desabilitando Voice over USB.")
        return self._send_at_command_and_parse("DISABLE_VOICE_OVER_USB", expected_response="OK")

    def get_voice_over_usb_status(self):
        """Obtém o status do Voice over USB."""
        logger.info("GetVoiceOverUSBStatus: Obtendo status Voice over USB.")
        return self._send_at_command_and_parse("GET_VOICE_OVER_USB_STATUS", expected_response="+QPCMV")

    # --- Métodos de Comandos Personalizados ---

    def send_custom_at_command(self, command, expected_response="OK", timeout=5):
        """
        Envia um comando AT personalizado.
        Retorna a resposta bruta do modem.
        """
        logger.info(f"SendCustomATCommand: Enviando comando personalizado: {command}")
        response = self.send_at_command(command, expected_response, timeout)
        return response
