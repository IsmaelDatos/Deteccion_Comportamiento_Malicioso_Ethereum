"""
Extracción de transacciones normales de wallets maliciosas usando Etherscan API V2.
Incluye manejo de rate-limit, reintentos y logging detallado.
"""

import os
import time
import json
import csv
import traceback
import threading
from datetime import datetime
import requests
from dotenv import load_dotenv
from tqdm import tqdm

# -------------------- CONFIGURACIÓN --------------------
load_dotenv()
API_KEY = os.getenv("API_KEY")
if not API_KEY:
    raise ValueError("No se encontró la API Key en .env (API_KEY)")

# Archivos
WALLETS_PATH = '../datos/crudo/carteras_maliciosas.csv' 
OUTPUT_PATH = '../datos/crudo/transacciones_maliciosas_crudo.json'
START_DATE = "2025-01-01"

# -------------------- AJUSTES ANTI-RATE-LIMIT --------------------
THREADS = 1                # Número de hilos (para evitar rate-limit)
DELAY_SECONDS = 1.0        # Pausa entre páginas de una misma wallet
REQUEST_TIMEOUT = 30       # Timeout de requests
MAX_RETRIES = 6            # Reintentos por fallo
INITIAL_BACKOFF = 1.5      # Backoff inicial en segundos
PAGE_SIZE = 1000           # Tamaño de página de transacciones

# -------------------- RATE LIMITER GLOBAL --------------------
class SimpleRateLimiter:
    def __init__(self, max_calls, per_seconds):
        self.max_calls = max_calls
        self.per_seconds = per_seconds
        self.lock = threading.Lock()
        self.calls = []

    def wait(self):
        with self.lock:
            now = time.time()
            # Eliminar llamadas antiguas
            while self.calls and self.calls[0] <= now - self.per_seconds:
                self.calls.pop(0)
            if len(self.calls) < self.max_calls:
                self.calls.append(now)
                return
            # Esperar hasta que haya slot
            to_wait = (self.calls[0] + self.per_seconds) - now
        time.sleep(to_wait)
        self.wait()

GLOBAL_RATE_LIMITER = SimpleRateLimiter(max_calls=4, per_seconds=1.0)

# -------------------- UTILIDADES --------------------
def log_and_print_error(msg):
    print(msg)

def mask_apikey_in_url(url, api_key):
    return url.replace(api_key, "API_KEY_REDACTED")

# -------------------- CLIENTE ETHERSCAN V2 --------------------
class EtherscanClientV2:
    BASE_URL = "https://api.etherscan.io/v2/api"

    def __init__(self, api_key: str = API_KEY, chainid: int = 1):
        self.api_key = api_key
        self.chainid = chainid
        self.session = requests.Session()
        self.base_params = {"apikey": self.api_key, "chainid": self.chainid}

    def _request_with_retries(self, params: dict):
        backoff = INITIAL_BACKOFF
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                all_params = {**self.base_params, **params}
                req = requests.Request('GET', self.BASE_URL, params=all_params)
                prepped = self.session.prepare_request(req)
                url = prepped.url
                masked_url = mask_apikey_in_url(url, self.api_key)

                # Rate limiter global
                GLOBAL_RATE_LIMITER.wait()

                resp = self.session.send(prepped, timeout=REQUEST_TIMEOUT)
                resp.raise_for_status()
                data = resp.json()

                # OK
                if data.get("status") == "1":
                    return data.get("result")

                msg = str(data.get("message") or "")
                # No transactions
                if "No transactions found" in msg:
                    return []

                # Rate-limit detectado
                if "rate limit" in msg.lower() or "max calls per sec" in msg.lower():
                    retry_after = None
                    try:
                        retry_after = int(resp.headers.get("Retry-After"))
                    except Exception:
                        retry_after = None
                    wait_time = retry_after if retry_after else backoff
                    log_and_print_error(f"Rate limit detectado (attempt {attempt}). Esperando {wait_time}s antes de reintentar. URL: {masked_url}")
                    time.sleep(wait_time)
                    backoff *= 2
                    continue

                # Otros NOTOK
                log_and_print_error(f"ERROR en respuesta Etherscan (attempt {attempt}) - URL: {masked_url} - message: {msg}")

            except requests.exceptions.RequestException as e:
                log_and_print_error(f"RequestException (attempt {attempt}) URL: {masked_url} - error: {e}")
            except Exception as e:
                tb = traceback.format_exc()
                log_and_print_error(f"Unexpected error (attempt {attempt}): {e}\n{tb}")

            # Backoff antes del siguiente intento
            if attempt < MAX_RETRIES:
                time.sleep(backoff)
                backoff *= 2

        log_and_print_error(f"Fallo persistente tras {MAX_RETRIES} intentos para params {params}")
        return None

    def get_normal_transactions(self, address: str, startblock: int = 0, endblock: int = 99999999, page: int = 1, offset: int = PAGE_SIZE, sort: str = "asc"):
        params = {
            "module": "account",
            "action": "txlist",
            "address": address,
            "startblock": startblock,
            "endblock": endblock,
            "page": page,
            "offset": offset,
            "sort": sort
        }
        return self._request_with_retries(params)

    def get_block_number_by_timestamp(self, timestamp: int, closest: str = "before") -> int:
        params = {"module": "block", "action": "getblocknobytime", "timestamp": timestamp, "closest": closest}
        result = self._request_with_retries(params)
        return int(result) if result else 0

# -------------------- FUNCIONES DE EXTRACCIÓN --------------------
def load_wallets_from_csv(csv_path):
    wallets = []
    try:
        with open(csv_path, newline='') as f:
            reader = csv.reader(f)
            for row in reader:
                if row:
                    wallets.append(row[0].strip())
    except Exception as e:
        raise FileNotFoundError(f"Error leyendo CSV: {csv_path} - {e}")
    return wallets

def extract_normal_transactions():
    print("Iniciando extracción — cargando wallets y cliente Etherscan V2...")
    try:
        wallets_to_extract = load_wallets_from_csv(WALLETS_PATH)
        print(f"Wallets a procesar: {len(wallets_to_extract)}")

        client = EtherscanClientV2()

        # Determinar bloque inicial
        start_timestamp = int(datetime.strptime(START_DATE, "%Y-%m-%d").timestamp())
        start_block = client.get_block_number_by_timestamp(start_timestamp)
        if start_block == 0:
            print("ERROR: No se pudo obtener el bloque inicial. Abortando.")
            return
        print(f"Start block desde {START_DATE}: {start_block}")

        all_transactions = []

        for i, address in enumerate(tqdm(wallets_to_extract, desc="Procesando wallets")):
            page = 1
            while True:
                txs = client.get_normal_transactions(address=address, startblock=start_block, page=page, offset=PAGE_SIZE)
                if txs is None:
                    log_and_print_error(f"ERROR crítico en wallet {address}, saltando página {page}")
                    break
                if not txs:
                    break

                # Añadir info extra
                for tx in txs:
                    tx["wallet_address"] = address
                    tx["is_malicious"] = 1
                all_transactions.extend(txs)

                # Pausa segura
                time.sleep(DELAY_SECONDS)

                if len(txs) < PAGE_SIZE:
                    break
                page += 1

        # Guardar resultados
        with open(OUTPUT_PATH, "w") as f:
            json.dump(all_transactions, f, indent=4)

        print(f"\nExtracción finalizada. Transacciones totales: {len(all_transactions)}")
        print(f"Archivo guardado en: {OUTPUT_PATH}")

    except Exception as e:
        tb = traceback.format_exc()
        print(f"Ocurrió un error general: {e}\n{tb}")

# -------------------- EJECUCIÓN --------------------
if __name__ == "__main__":
    extract_normal_transactions()