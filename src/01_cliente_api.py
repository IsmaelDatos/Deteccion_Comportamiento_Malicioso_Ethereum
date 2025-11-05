import os
import requests
from datetime import datetime
from dotenv import load_dotenv
import time

# --- Cargar variables de entorno ---
load_dotenv()
API_KEY = os.getenv("API_KEY")

if not API_KEY:
    raise ValueError("API_KEY no encontrada en el archivo .env. Asegúrese de que existe.")

# --- CONFIGURACIÓN GLOBAL ---
BASE_URL = "https://api.etherscan.io/v2/api"
CHAIN_ID = "1"  # Ethereum Mainnet
PAGE_SIZE = 1000


class EtherscanClient:
    """Cliente para interactuar con la API de Etherscan V2 (versión gratuita)."""

    def __init__(self, max_retries: int = 3, retry_delay: int = 2, debug: bool = False):
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.debug = debug
        print("Etherscan Client inicializado correctamente (modo silencioso activado por defecto).")

    # -------------------------------------------------
    # MÉTODO INTERNO: Solicitudes con reintentos
    # -------------------------------------------------
    def _make_request(self, params):
        """Construye y ejecuta la solicitud a la API de Etherscan V2."""
        all_params = {**params, "apikey": API_KEY, "chainid": CHAIN_ID}
        url = f"{BASE_URL}?{requests.compat.urlencode(all_params)}"

        for attempt in range(1, self.max_retries + 1):
            try:
                response = requests.get(BASE_URL, params=all_params, timeout=15)
                response.raise_for_status()
                data = response.json()

                if data.get("status") == "1":
                    return data.get("result")

                elif data.get("message") == "No transactions found" and data.get("result") == []:
                    if self.debug:
                        print(f"No se encontraron datos para los parámetros: {params}")
                    return []

                else:
                    if self.debug:
                        print(f"Etherscan (intento {attempt}) → {data.get('message')}")
                        print(f"   URL: {url}")
                        print(f"   Detalle: {data.get('result')}")
                    time.sleep(self.retry_delay)

            except requests.exceptions.RequestException as e:
                if self.debug:
                    print(f"Error HTTP (intento {attempt}): {e}")
                time.sleep(self.retry_delay)
            except Exception as e:
                if self.debug:
                    print(f"Error inesperado (intento {attempt}): {e}")
                time.sleep(self.retry_delay)

        if self.debug:
            print("Fallaron todos los intentos para la solicitud.")
        return None

    # -------------------------------------------------
    # ENDPOINTS DISPONIBLES
    # -------------------------------------------------
    def get_normal_transactions(self, address: str, startblock: int = 0,
                                endblock: int = 9999999999, sort: str = "asc",
                                page: int = 1, offset: int = 1000):
        """Obtiene transacciones normales (ETH) por dirección."""
        params = {
            "module": "account",
            "action": "txlist",
            "address": address,
            "startblock": startblock,
            "endblock": endblock,
            "sort": sort,
            "page": page,
            "offset": offset,
        }
        if self.debug:
            print(f"Consultando transacciones para: {address}")
        return self._make_request(params)

    def get_balance(self, address: str):
        """Obtiene el balance nativo (ETH) de una dirección."""
        params = {
            "module": "account",
            "action": "balance",
            "address": address,
            "tag": "latest",
        }
        return self._make_request(params)

    def get_block_number_by_timestamp(self, timestamp: int, closest: str = "before"):
        """Obtiene el número de bloque más cercano a un timestamp dado."""
        params = {
            "module": "block",
            "action": "getblocknobytime",
            "timestamp": timestamp,
            "closest": closest,
        }
        return self._make_request(params)

    def get_block_by_number(self, blockno, full_transactions: bool = True):
        """Obtiene información de un bloque específico (Proxy API)."""
        if isinstance(blockno, int):
            blockno = hex(blockno)
        params = {
            "module": "proxy",
            "action": "eth_getBlockByNumber",
            "tag": blockno,
            "boolean": str(full_transactions).lower(),
        }
        return self._make_request(params)

    # -------------------------------------------------
    # Obtener wallets activas recientes
    # -------------------------------------------------
    def get_recent_active_wallets(self, hours_back: int = 1, max_wallets: int = 50):
        """Obtiene direcciones recientes sin usar endpoints PRO."""
        if self.debug:
            print(f"Buscando carteras activas en las últimas {hours_back} horas...")

        now_ts = int(datetime.now().timestamp())
        start_ts = now_ts - (hours_back * 3600)

        start_block_hex = self.get_block_number_by_timestamp(start_ts)
        end_block_hex = self.get_block_number_by_timestamp(now_ts)

        try:
            start_block = int(start_block_hex, 0)
            end_block = int(end_block_hex, 0)
        except Exception:
            if self.debug:
                print("Error al convertir número de bloque desde timestamp.")
            return []

        wallets = set()
        for block_num in range(end_block, start_block, -1):
            block_data = self.get_block_by_number(block_num, full_transactions=True)
            if not block_data or "transactions" not in block_data:
                continue

            for tx in block_data["transactions"]:
                frm = tx.get("from")
                if frm:
                    wallets.add(frm.lower())
                if len(wallets) >= max_wallets:
                    if self.debug:
                        print(f"Se obtuvieron {len(wallets)} carteras activas recientes.")
                    return list(wallets)

        if self.debug:
            print(f"Solo se encontraron {len(wallets)} carteras activas en el rango.")
        return list(wallets)
