# src/modem/at_commands.py

# Este dicionário deve conter os comandos AT mapeados para suas funções e formatos.
# AT_COMMANDS será acessado por ModemController
AT_COMMANDS = {
    # Comandos de Controle Básico
    "POWER_OFF": {"command": "AT+QPOWD=1", "expected_response": "POWERED DOWN"},
    "REBOOT": {"command": "AT+CFUN=1,1", "expected_response": "OK"},
    "FACTORY_RESET": {"command": "AT&F", "expected_response": "OK"},
    "SET_URC_OUTPUT_PORT": {"command": 'AT+QURCCFG="urcport","{}"', "expected_response": "OK"},
    "GET_URC_OUTPUT_PORT": {"command": 'AT+QURCCFG="urcport"', "expected_response": "+QURCCFG"},

    # Comandos de Informação e Status
    "PRODUCT_INFO": {"command": "ATI", "expected_response": "Quectel"},
    "GET_IMEI": {"command": "AT+CGSN", "expected_response": "OK"},
    "GET_IMSI": {"command": "AT+CIMI", "expected_response": "OK"},
    "GET_ICCID": {"command": "AT+QCCID", "expected_response": "+QCCID"},
    "GET_SIM_STATUS": {"command": "AT+QSIMSTAT?", "expected_response": "+QSIMSTAT"},
    "GET_BATTERY_STATUS": {"command": "AT+CBC", "expected_response": "+CBC"},
    "GET_CLOCK": {"command": "AT+CCLK?", "expected_response": "+CCLK"},
    "GET_ADC_VALUE": {"command": "AT+QADC={}", "expected_response": "+QADC"},

    # Comandos de Rede e APN
    "GET_SIGNAL_QUALITY": {"command": "AT+CSQ", "expected_response": "+CSQ"},
    "GET_NETWORK_INFO": {"command": "AT+QNWINFO", "expected_response": "+QNWINFO"},
    "GET_NETWORK_REGISTRATION_STATUS": {"command": "AT+CREG?", "expected_response": "+CREG"},
    "DEFINE_APN": {"command": 'AT+CGDCONT={},"{}","{}"', "expected_response": "OK"}, # CID, PDP_Type, APN
    "ACTIVATE_PDP_CONTEXT": {"command": "AT+CGACT=1,{}", "expected_response": "OK"}, # CID
    "DEACTIVATE_PDP_CONTEXT": {"command": "AT+CGACT=0,{}", "expected_response": "OK"}, # CID
    "GET_PDP_ADDRESS": {"command": "AT+CGPADDR={}", "expected_response": "+CGPADDR"}, # CID
    "SET_NETWORK_SCAN_MODE": {"command": 'AT+QCFG="nwscanmode",{},{}', "expected_response": "OK"}, # mode, effect
    "GET_NETWORK_SCAN_MODE": {"command": 'AT+QCFG="nwscanmode"', "expected_response": "+QCFG"},
    "SET_ROAMING_SERVICE": {"command": 'AT+QCFG="roamservice",{},{}', "expected_response": "OK"}, # mode, effect
    "GET_ROAMING_SERVICE": {"command": 'AT+QCFG="roamservice"', "expected_response": "+QCFG"},
    "SET_BANDS": {"command": 'AT+QCFG="band","{}","{}","{}",{}', "expected_response": "OK"}, # bandval, ltebandval, tdsbandval, effect
    "GET_BANDS": {"command": 'AT+QCFG="band"', "expected_response": "+QCFG"},

    # Comandos de SMS
    "SEND_SMS_INIT": {"command": 'AT+CMGS="{}"', "expected_response": ">"}, # Number, expects prompt
    "SEND_SMS_CONTENT": {"command": '{}\x1A', "expected_response": "OK"}, # Message + CTRL+Z
    "READ_ALL_SMS_ADVANCED": {"command": 'AT+CMGL="ALL"', "expected_response": "OK"}, # Para a função de SMS avançado
    "READ_SMS_BY_INDEX": {"command": "AT+CMGR={}", "expected_response": "OK"},
    "DELETE_SMS_BY_INDEX": {"command": "AT+CMGD={}", "expected_response": "OK"},
    "DELETE_ALL_SMS": {"command": "AT+CMGD=1,4", "expected_response": "OK"}, # Apaga todas as mensagens

    # Comandos de Chamada
    "DIAL_CALL": {"command": "ATD{};", "expected_response": "OK"},
    "HANGUP_CALL": {"command": "ATH", "expected_response": "OK"},
    "ANSWER_CALL": {"command": "ATA", "expected_response": "OK"},
    "GET_CALL_STATUS": {"command": "AT+CLCC", "expected_response": "+CLCC"},

    # Comandos de Áudio
    "SET_SPEAKER_VOLUME": {"command": "AT+CLVL={}", "expected_response": "OK"},
    "MUTE_MICROPHONE": {"command": "AT+CMUT={}", "expected_response": "OK"}, # 0=desmuta, 1=muta
    "SET_AUDIO_LOOP_TEST": {"command": "AT+QAUDLOOP={}", "expected_response": "OK"}, # 0=off, 1=on
    "SET_AUDIO_MODE": {"command": "AT+QAUDMOD={}", "expected_response": "OK"},
    "GET_AUDIO_MODE": {"command": "AT+QAUDMOD?", "expected_response": "+QAUDMOD"},
    "SET_MIC_GAINS_FULL": {"command": "AT+QMIC={},{}", "expected_response": "OK"}, # txgain, txdgain
    "SET_MIC_GAINS_TXGAIN_ONLY": {"command": "AT+QMIC={}", "expected_response": "OK"}, # txgain
    "GET_MIC_GAINS": {"command": "AT+QMIC?", "expected_response": "+QMIC"},
    "SET_RX_GAINS": {"command": "AT+QRXGAIN={}", "expected_response": "OK"},
    "GET_RX_GAINS": {"command": "AT+QRXGAIN?", "expected_response": "+QRXGAIN"},
    "CONFIG_DAI": {"command": "AT+QDAI={},{},{},{},{},{},{},{}", "expected_response": "OK"}, # io, mode, fsync, clock, format, sample, num_slots, slot_mapping

    # Comandos de GPS e USB
    "ENABLE_GPS": {"command": "AT+QGPS=1", "expected_response": "OK"},
    "DISABLE_GPS": {"command": "AT+QGPS=0", "expected_response": "OK"},
    "GET_GPS_LOCATION": {"command": "AT+QGPSLOC?", "expected_response": "+QGPSLOC"},
    "SET_GPS_OUTPORT": {"command": 'AT+QGPSCFG="outport","{}"', "expected_response": "OK"},
    "GET_GPS_OUTPORT": {"command": 'AT+QGPSCFG="outport"', "expected_response": "+QGPSCFG"},
    "GET_USBCFG": {"command": 'AT+QCFG="USBCFG"', "expected_response": "+QCFG"},
    "ENABLE_VOICE_OVER_USB": {"command": "AT+QPCMV=1,{}", "expected_response": "OK"},
    "DISABLE_VOICE_OVER_USB": {"command": "AT+QPCMV=0", "expected_response": "OK"},
    "GET_VOICE_OVER_USB_STATUS": {"command": "AT+QPCMV?", "expected_response": "+QPCMV"},
}
