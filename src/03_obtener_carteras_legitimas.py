"""
Extrae direcciones de wallets "legítimas" de bloques recientes de Ethereum
y las guarda en un CSV para usar como datos de contraste con wallets maliciosas.
"""

import os
import time
import csv
import traceback
import threading
import requests
from dotenv import load_dotenv
from tqdm import tqdm

# -------------------- CONFIGURACIÓN --------------------
load_dotenv()
API_KEY = os.getenv("API_KEY")
if not API_KEY:
    raise ValueError("No se encontró la API Key en .env (API_KEY).")

# Archivos de salida
OUTPUT_WALLETS_PATH = '../datos/crudo/carteras_legitimas.csv'
TARGET_WALLETS = 50        # Número de wallets legítimas a obtener

# -------------------- RATE LIMITER --------------------
class SimpleRateLimiter:
    def __init__(self, max_calls=4, per_seconds=2.0):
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

# -------------------- CLIENTE ETHERSCAN --------------------
class EtherscanClient:
    BASE_URL = "https://api.etherscan.io/v2/api"

    def __init__(self, api_key: str = API_KEY, chainid: int = 1):
        self.api_key = api_key
        self.chainid = chainid
        self.session = requests.Session()
        self.base_params = {"apikey": self.api_key, "chainid": self.chainid}

    def _request_with_retries(self, params: dict, max_retries=3):
        backoff = 1.0
        for attempt in range(1, max_retries + 1):
            try:
                all_params = {**self.base_params, **params}
                
                # Rate limiter global
                GLOBAL_RATE_LIMITER.wait()

                resp = self.session.get(self.BASE_URL, params=all_params, timeout=30)
                resp.raise_for_status()
                data = resp.json()

                if data.get("status") == "1" or data.get("jsonrpc") == "2.0":
                    return data.get("result")

                # Manejo de errores específicos
                msg = str(data.get("message") or "")
                if "No transactions found" in msg or "Block number already pass" in msg:
                    return [] if params.get("module") == "account" else None

                # Rate limit
                if "rate limit" in msg.lower() or data.get("status") == "0":
                    print(f"Rate limit detectado (intento {attempt}), esperando {backoff}s...")
                    time.sleep(backoff)
                    backoff *= 2
                    continue

                print(f"Error en respuesta: {msg}")

            except requests.exceptions.RequestException as e:
                print(f"Error de conexión (intento {attempt}): {e}")
            
            if attempt < max_retries:
                time.sleep(backoff)
                backoff *= 2

        print(f"Fallo persistente tras {max_retries} intentos")
        return None

    def eth_block_number(self):
        """Obtiene el último número de bloque"""
        params = {"module": "proxy", "action": "eth_blockNumber"}
        return self._request_with_retries(params)

    def eth_get_block_by_number(self, block_number_hex: str, full_tx_objects: bool = True):
        """Obtiene información de un bloque específico"""
        params = {
            "module": "proxy",
            "action": "eth_getBlockByNumber",
            "tag": block_number_hex,
            "boolean": str(full_tx_objects).lower()
        }
        return self._request_with_retries(params)

# -------------------- FUNCIONES PRINCIPALES --------------------

def get_legit_wallets(client: EtherscanClient) -> list:
    """
    Extrae direcciones de wallets 'from' de bloques recientes.
    Estas son consideradas 'legítimas' por estar activas en la red.
    """
    print("Buscando direcciones de wallets legítimas en bloques recientes...")
    
    wallets = set()
    
    # Obtener bloque actual
    current_block_hex = client.eth_block_number()
    if not current_block_hex:
        print("Error: No se pudo obtener el último bloque")
        return []

    current_block_num = int(current_block_hex, 16)
    print(f"Bloque actual: {current_block_num}")
    
    pbar = tqdm(total=TARGET_WALLETS, desc="Recopilando wallets", unit="wallet")

    # Escanear bloques desde el actual hacia atrás
    blocks_scanned = 0
    while len(wallets) < TARGET_WALLETS and current_block_num >= 0 and blocks_scanned < 100:
        block_hex = hex(current_block_num)
        block_data = client.eth_get_block_by_number(block_hex, full_tx_objects=True)

        if block_data and "transactions" in block_data:
            transactions = block_data["transactions"]
            
            for tx in transactions:
                wallet_address = tx.get("from")
                if wallet_address:
                    # Normalizar dirección
                    wallet_address = wallet_address.lower()
                    if wallet_address not in wallets:
                        wallets.add(wallet_address)
                        pbar.update(1)
                        
                        if len(wallets) >= TARGET_WALLETS:
                            break
            
            blocks_scanned += 1
            
        current_block_num -= 1
        time.sleep(0.2)  # Pausa entre bloques

    pbar.close()
    
    final_wallets = list(wallets)[:TARGET_WALLETS]
    print(f"Encontradas {len(final_wallets)} wallets legítimas escaneando {blocks_scanned} bloques")
    
    return final_wallets

def save_wallets_to_csv(wallets: list, path: str):
    """Guarda las wallets en un archivo CSV"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    
    with open(path, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['address'])  # Header
        for wallet in wallets:
            writer.writerow([wallet])
    
    print(f"Guardadas {len(wallets)} wallets en: {path}")

# -------------------- EJECUCIÓN --------------------
if __name__ == "__main__":
    try:
        print("Iniciando extracción de wallets legítimas...")
        print(f"API Key: {'***' + API_KEY[-4:] if API_KEY else 'NO ENCONTRADA'}")
        
        client = EtherscanClient()
        
        # Extraer wallets
        legit_wallets = get_legit_wallets(client)
        
        if legit_wallets:
            # Guardar resultados
            save_wallets_to_csv(legit_wallets, OUTPUT_WALLETS_PATH)
            
            print(f"\n Proceso completado exitosamente!")
            print(f" Wallets obtenidas: {len(legit_wallets)}")
            print(f" Archivo: {OUTPUT_WALLETS_PATH}")
            
            # Mostrar primeras 5 como ejemplo
            print(f"\n Primeras 5 wallets:")
            for i, wallet in enumerate(legit_wallets[:5]):
                print(f"  {i+1}. {wallet}")
                
        else:
            print("No se pudieron obtener wallets legítimas")

    except Exception as e:
        print(f"Error durante la ejecución: {e}")
        traceback.print_exc()