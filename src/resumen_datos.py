#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import json
import pandas as pd

# -------------------- CONFIGURACIÓN DE ARCHIVOS --------------------
LEGIT_PATH = '../datos/crudo/transacciones_legitimas_crudo.json'
MALICIOUS_PATH = '../datos/crudo/transacciones_maliciosas_crudo.json'

def get_stats(relative_path: str, dataset_name: str) -> dict:
    """Carga, cuenta transacciones y wallets, y devuelve un diccionario de estadísticas."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    full_path = os.path.abspath(os.path.join(script_dir, relative_path))
    
    stats = {"Dataset": dataset_name, "Transacciones": 0, "Wallets Únicas": 0}
    
    try:
        with open(full_path, 'r') as f:
            data = json.load(f)
        
        if data and isinstance(data, list):
            df = pd.DataFrame(data)
            stats["Transacciones"] = len(df)
            # La columna que contiene las wallets es 'wallet_address'
            stats["Wallets Únicas"] = df['wallet_address'].nunique()
            
    except FileNotFoundError:
        print(f"ERROR: Archivo no encontrado en: {full_path}")
    except Exception as e:
        print(f"ERROR inesperado al procesar {dataset_name}: {e}")

    return stats

# -------------------- EJECUCIÓN PRINCIPAL --------------------
if __name__ == "__main__":
    
    print("Iniciando Resumen Rápido de Datasets...")

    # 1. Obtener estadísticas
    stats_legit = get_stats(LEGIT_PATH, "Wallets Legítimas")
    stats_malicious = get_stats(MALICIOUS_PATH, "Wallets Maliciosas")

    # 2. Construir DataFrame y mostrar
    summary_df = pd.DataFrame([stats_legit, stats_malicious])
    
    print("\n" + "="*50)
    print("Resumen de Wallets y Transacciones")
    print("="*50)
    
    # Mostrar el DataFrame de forma limpia
    # Usamos f-string para formatear los números con comas (miles)
    summary_df['Transacciones'] = summary_df['Transacciones'].apply(lambda x: f"{x:,}")
    
    # Imprimir la tabla de Pandas
    print(summary_df.to_string(index=False))
    
    print("="*50)