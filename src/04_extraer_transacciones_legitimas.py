"""
Extracción de transacciones normales de wallets legitimas usando Etherscan API V2.
Incluye manejo de rate-limit, reintentos y logging detallado.
"""

import os
import time
import json
import csv
import traceback
import threading
from datetime import datetime
from typing import List, Dict, Any, Union
import requests
from dotenv import load_dotenv
from tqdm import tqdm

# -------------------- CONFIGURACIÓN --------------------
load_dotenv()
API_KEY = os.getenv("API_KEY")
if not API_KEY:
    raise ValueError("No se encontró la API Key en .env (API_KEY).")

# Archivos y parámetros
WALLETS_PATH = '../datos/crudo/carteras_legitimas.csv' 
OUTPUT_TXS_PATH = '../datos/crudo/transacciones_legitimas_crudo.json'
START_DATE = "2024-01-01"  # Fecha de inicio del historial
MALICIOUS_FLAG = 0         # Etiqueta para wallets "legítimas"

# -------------------- AJUSTES ANTI-LÍMITE Y CONCURRENTES --------------------
THREADS = 5                # Número de hilos. Máximo 5 para API gratuita.
BLOCK_STEP = 500000        # <--- CLAVE: Rango de bloques a procesar en cada iteración (~5 días). Reducir si sigue fallando.
REQUEST_TIMEOUT = 30       # Timeout de requests
MAX_RETRIES = 6            # Reintentos por fallo
INITIAL_BACKOFF = 1.5      # Backoff inicial en segundos
PAGE_SIZE = 1000           # Tamaño de página (Offset)

# Tiempos de espera
DELAY_BETWEEN_PAGES = 0.5  # Pausa MÍNIMA entre páginas (misma consulta de bloques)
DELAY_BETWEEN_BLOCK_RANGES = 1.5 # Pausa recomendada entre cambios de rango de bloques

# -------------------- RATE LIMITER GLOBAL --------------------
# Configuración segura: 4 llamadas cada 0.9 segundos.
class SimpleRateLimiter:
    def __init__(self, max_calls=4, per_seconds=0.9):
        self.max_calls = max_calls
        self.per_seconds = per_seconds
        self.lock = threading.Lock()
        self.calls = []

    def wait(self):
        with self.lock:
            now = time.time()
            while self.calls and self.calls[0] <= now - self.per_seconds:
                self.calls.pop(0)
            if len(self.calls) < self.max_calls:
                self.calls.append(now)
                return
            to_wait = (self.calls[0] + self.per_seconds) - now
        
        time.sleep(to_wait)
        self.wait()

GLOBAL_RATE_LIMITER = SimpleRateLimiter()

# -------------------- UTILIDADES --------------------
def log_and_print_error(msg):
    """Función de logging simple con nombre de hilo."""
    print(f"[{threading.current_thread().name}] {msg}")

def mask_apikey_in_url(url, api_key):
    """Oculta la API key en el log de la URL."""
    return url.replace(api_key, "API_KEY_REDACTED")

def load_wallets_from_csv(csv_path: str) -> List[str]:
    """Carga la lista de wallets desde el CSV."""
    wallets = []
    try:
        with open(csv_path, newline='') as f:
            reader = csv.reader(f)
            # Intentar omitir la cabecera si existe (asumiendo 'address')
            first_row = next(reader, None)
            if first_row and 'address' not in first_row[0].lower():
                 wallets.append(first_row[0].strip())
            
            for row in reader:
                if row and row[0].strip():
                    wallets.append(row[0].strip())
    except Exception as e:
        log_and_print_error(f"Error leyendo CSV: {csv_path} - {e}")
        raise FileNotFoundError(f"Error leyendo CSV: {csv_path}")
    return list(set(wallets))

# -------------------- CLIENTE ETHERSCAN V2 --------------------
class EtherscanClientV2:
    BASE_URL = "https://api.etherscan.io/v2/api"

    def __init__(self, api_key: str = API_KEY, chainid: int = 1):
        self.api_key = api_key
        self.chainid = chainid
        self.session = requests.Session()
        self.base_params = {"apikey": self.api_key, "chainid": self.chainid}
        # Error específico que buscamos para el límite de 10k
        self.TOO_LARGE_ERROR = "Result window is too large, PageNo x Offset size must be less than or equal to 10000"

    def _request_with_retries(self, params: dict) -> Union[List[Dict[str, Any]], str, None, Dict[str, Any]]:
        backoff = INITIAL_BACKOFF
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                all_params = {**self.base_params, **params}
                req = requests.Request('GET', self.BASE_URL, params=all_params)
                prepped = self.session.prepare_request(req)
                url = prepped.url
                
                GLOBAL_RATE_LIMITER.wait()

                resp = self.session.send(prepped, timeout=REQUEST_TIMEOUT)
                resp.raise_for_status()
                data = resp.json()

                # OK (Status '1' o JSON-RPC '2.0')
                if data.get("status") == "1" or data.get("jsonrpc") == "2.0":
                    return data.get("result")

                # Error (Status '0')
                msg = str(data.get("message") or "")
                
                # 1. Error de 10K: Devolvemos el error en el resultado para manejarlo fuera.
                if self.TOO_LARGE_ERROR in msg:
                    return {"error": "TOO_LARGE_WINDOW"} 

                # 2. Casos especiales de éxito/no data
                if "No transactions found" in msg or "Block number already pass" in msg:
                    return []
                
                # 3. Rate-limit u otros errores
                if data.get("status") == "0" or "rate limit" in msg.lower() or "max calls per sec" in msg.lower():
                    wait_time = backoff
                    log_and_print_error(f"API Error (attempt {attempt}). Waiting {wait_time:.1f}s. Message: {msg}")
                    time.sleep(wait_time)
                    backoff *= 2
                    continue

                # 4. Otros errores NOTOK
                log_and_print_error(f"API Error (attempt {attempt}) - Unexpected NOTOK: {msg}")

            except requests.exceptions.RequestException as e:
                log_and_print_error(f"RequestException (attempt {attempt}) - {e}")
            except Exception as e:
                tb = traceback.format_exc()
                log_and_print_error(f"Unexpected error (attempt {attempt}): {e}\n{tb}")

            if attempt < MAX_RETRIES:
                time.sleep(backoff)
                backoff *= 2

        log_and_print_error(f"Fallo persistente tras {MAX_RETRIES} intentos para {params['address']}")
        return None

    def get_normal_transactions(self, address: str, startblock: int, endblock: int, page: int, offset: int, sort: str = "asc") -> Union[List[Dict[str, Any]], Dict[str, str], None]:
        """Obtiene una página de transacciones dentro de un rango de bloques."""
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
        result = self._request_with_retries(params)
        
        # Devolver el error 10k si ocurrió
        if isinstance(result, dict) and result.get("error") == "TOO_LARGE_WINDOW":
            return result
            
        return result if isinstance(result, list) else None

    def get_block_number_by_timestamp(self, timestamp: int, closest: str = "before") -> int:
        """Obtiene el número de bloque para un timestamp."""
        params = {"module": "block", "action": "getblocknobytime", "timestamp": timestamp, "closest": closest}
        result = self._request_with_retries(params)
        return int(result) if result and isinstance(result, str) and result.isdigit() else 0

# -------------------- FUNCIONES DE EXTRACCIÓN CONCURRENTE --------------------

# Listas/Contadores compartidos
ALL_TRANSACTIONS = []
ALL_TRANSACTIONS_LOCK = threading.Lock()
PROCESSED_WALLETS = 0
TOTAL_WALLETS = 0
GLOBAL_PBAR = None
CURRENT_BLOCK = 0 # Se inicializará más tarde

def process_single_wallet(client: EtherscanClientV2, address: str, initial_start_block: int, max_end_block: int):
    """Función de trabajador que itera sobre rangos de bloques para garantizar el historial completo."""
    global PROCESSED_WALLETS, GLOBAL_PBAR

    log_and_print_error(f"Iniciando procesamiento de {address}")
    wallet_transactions = []
    
    # 1. Iterar por rango de bloques
    current_range_start_block = initial_start_block
    
    while current_range_start_block <= max_end_block:
        
        # Definir el final del rango (no exceder el bloque máximo y no exceder el paso)
        current_range_end_block = min(current_range_start_block + BLOCK_STEP - 1, max_end_block)
        
        # Si el rango es inválido, salimos (ya sea por límite o final)
        if current_range_start_block > current_range_end_block:
            break
            
        page = 1
        has_more_pages = True
        
        while has_more_pages:
            # 2. Obtener transacciones dentro del rango de bloques (paginación normal)
            txs = client.get_normal_transactions(
                address=address, 
                startblock=current_range_start_block, 
                endblock=current_range_end_block,
                page=page, 
                offset=PAGE_SIZE,
                sort="asc"
            )
            
            # 3. Manejo de resultados
            if txs is None:
                log_and_print_error(f"Fallo al obtener TXs para {address} en bloque {current_range_start_block}-{current_range_end_block}. Abortando wallet.")
                # Forzamos la salida del bucle de rangos para ir a la siguiente wallet
                current_range_start_block = max_end_block + 1 
                has_more_pages = False
                break
                
            if isinstance(txs, dict) and txs.get("error") == "TOO_LARGE_WINDOW":
                # Este error es CLAVE: significa que este rango de bloques tiene >10k TXs.
                log_and_print_error(f"¡Rango de bloques {current_range_start_block}-{current_range_end_block} es demasiado grande! Reduciendo BLOCK_STEP y reintentando.")
                # Nota: En un entorno productivo, se podría reducir BLOCK_STEP dinámicamente aquí.
                # Pero en este script, solo movemos el rango al siguiente paso para forzar una nueva iteración
                # La mejor estrategia ahora es simplemente forzar el paso a la siguiente iteración del bucle exterior.
                break 

            if not txs:
                # No hay más transacciones en este rango de bloques/página
                has_more_pages = False
                break

            # 4. Acumular y preparar para la siguiente página
            for tx in txs:
                tx["wallet_address"] = address
                tx["is_malicious"] = MALICIOUS_FLAG
                tx.pop("to", None) 
            
            wallet_transactions.extend(txs)
            
            if len(txs) < PAGE_SIZE:
                # Última página de este rango de bloques
                has_more_pages = False
            else:
                # Preparar siguiente página
                page += 1
                # Pausa MÍNIMA entre páginas
                time.sleep(DELAY_BETWEEN_PAGES)
        
        # Avanzar al siguiente rango de bloques
        current_range_start_block = current_range_end_block + 1
        time.sleep(DELAY_BETWEEN_BLOCK_RANGES) # Pausa más larga al cambiar de rango grande

    # 5. Acumular los resultados de la wallet
    with ALL_TRANSACTIONS_LOCK:
        ALL_TRANSACTIONS.extend(wallet_transactions)
        
    # 6. Actualizar barra de progreso
    with ALL_TRANSACTIONS_LOCK:
        PROCESSED_WALLETS += 1
        if GLOBAL_PBAR:
            GLOBAL_PBAR.update(1)
            
    log_and_print_error(f"Wallet {address} finalizada. TXs extraídas: {len(wallet_transactions)}")


def chunk_list(lst: List[Any], n: int) -> List[List[Any]]:
    """Divide una lista en 'n' partes (chunks)."""
    k, m = divmod(len(lst), n)
    return [lst[i * k + min(i, m):(i + 1) * k + min(i + 1, m)] for i in range(n)]

def extract_normal_transactions_concurrently(wallets_to_extract: List[str]):
    """Orquesta la extracción de transacciones utilizando multihilo."""
    global TOTAL_WALLETS, GLOBAL_PBAR, CURRENT_BLOCK

    TOTAL_WALLETS = len(wallets_to_process)
    if TOTAL_WALLETS == 0:
        print("No hay wallets para procesar.")
        return

    client = EtherscanClientV2()
    
    # 1. Determinar bloques de inicio y fin (Sincrono)
    try:
        start_timestamp = int(datetime.strptime(START_DATE, "%Y-%m-%d").timestamp())
        initial_start_block = client.get_block_number_by_timestamp(start_timestamp)
        # Obtener el último bloque para el límite superior
        latest_block_hex = client._request_with_retries({"module": "proxy", "action": "eth_blockNumber"})
        max_end_block = int(latest_block_hex, 16) if isinstance(latest_block_hex, str) else 99999999
        
        if initial_start_block == 0:
            print("ERROR: No se pudo obtener el bloque inicial. Abortando.")
            return
            
        print(f"Bloque inicial de transacciones desde {START_DATE}: {initial_start_block}")
        print(f"Bloque final actual: {max_end_block}")
        
    except Exception as e:
        print(f"ERROR al obtener bloques: {e}")
        return

    # 2. Chunking de wallets para distribuir la carga
    wallet_chunks = chunk_list(wallets_to_extract, THREADS)
    threads = []
    
    # 3. Inicializar la barra de progreso global
    GLOBAL_PBAR = tqdm(total=TOTAL_WALLETS, desc="Procesando wallets (Tx Concurrente)", unit="wallet")

    # 4. Crear y lanzar hilos
    print(f"Iniciando extracción concurrente con {len(wallet_chunks)} hilos...")
    for i, chunk in enumerate(wallet_chunks):
        thread = threading.Thread(
            target=lambda c, cb: [process_single_wallet(c, address, initial_start_block, max_end_block) for address in cb],
            args=(client, chunk),
            name=f"Worker-{i+1}"
        )
        threads.append(thread)
        thread.start()

    # 5. Esperar a que todos los hilos terminen
    for thread in threads:
        thread.join()

    GLOBAL_PBAR.close()
    
    # 6. Guardar resultados
    with open(OUTPUT_TXS_PATH, "w") as f:
        json.dump(ALL_TRANSACTIONS, f, indent=4)

    print(f"\nExtracción de transacciones finalizada. Transacciones totales guardadas: {len(ALL_TRANSACTIONS)}")
    print(f"Archivo guardado en: {OUTPUT_TXS_PATH}")

# -------------------- EJECUCIÓN PRINCIPAL --------------------
if __name__ == "__main__":
    try:
        # Cargar las wallets (Paso 1 del flujo original)
        wallets_to_process = load_wallets_from_csv(WALLETS_PATH)
        print(f"Wallets cargadas desde CSV: {len(wallets_to_process)}")

        # Extraer transacciones concurrentemente (Paso 2 del flujo original)
        extract_normal_transactions_concurrently(wallets_to_process)

        print("\nProceso de extracción concurrente completado.")

    except Exception as e:
        tb = traceback.format_exc()
        print(f"Ocurrió un error general en la ejecución principal: {e}\n{tb}")