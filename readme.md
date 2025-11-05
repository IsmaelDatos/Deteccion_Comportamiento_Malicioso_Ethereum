# 🛡️ CLASIFICADOR DE COMPORTAMIENTO MALICIOSO EN ETHEREUM

Este proyecto implementa un sistema de **Detección de Fraude** y dispersión de fondos en la cadena de bloques de Ethereum utilizando técnicas de Minería de Características, Reducción de Dimensionalidad (PCA/LDA) y Modelos de Aprendizaje Automático (MLP). El objetivo es identificar carteras asociadas a actividades ilícitas (como el hackeo a Bybit en 2025) a través de sus patrones de comportamiento transaccional.

-----

## 💡 ORIGEN Y MOTIVACIÓN DEL PROYECTO

El proyecto nace directamente como respuesta al **histórico hackeo masivo sufrido por la plataforma Bybit a inicios de 2025**. Ante la necesidad de rastrear y clasificar las carteras que dispersaron los fondos robados, el proyecto se propuso desarrollar una herramienta analítica automatizada.

El conjunto de datos fundamental para la **Clase Maliciosa (Clase 1)** se obtuvo a partir de una lista oficial de **51 carteras de criptomonedas** asociadas directamente al incidente, publicada en una alerta de seguridad por el **FBI** (Internet Crime Complaint Center - IC3).

-----

## 🚀 ESTRUCTURA DEL PROYECTO

La metodología de Machine Learning (ML) se divide en directorios que reflejan el ciclo de vida del dato:

```
.
├── cuadernos/             # Cuadernos de análisis y experimentación (.ipynb)
├── datos/                 # Almacén central de datasets
│   ├── crudo/             # Datos sin procesar (TXs de Etherscan, listas de carteras)
│   ├── intermedio/        # Características extraídas (antes de PCA/LDA)
│   └── procesado/         # Dataset final para entrenamiento/prueba (escalado y reducido)
├── modelos/               # Modelos entrenados (MLP), Scaler, PCA, LDA
└── src/                   # Módulos principales de Python para extracción y Feature Engineering
```

-----

## ⚙️ CONFIGURACIÓN Y EJECUCIÓN

### 1\. Requisitos y Configuración de API

Asegúrese de tener Python 3.10+ y que todas las dependencias (`scikit-learn`, `pandas`, etc.) estén instaladas.

Este proyecto utiliza la **API V2 de Etherscan** (Nivel Gratuito). Se requiere una clave de API, la cual debe guardarse en un archivo llamado `.env` en la raíz del proyecto, con la siguiente sintaxis: `API_KEY=SuClavePersonalDeEtherscan`.

### 2\. Flujo de Ejecución (Pipeline)

El proyecto se ejecuta siguiendo la secuencia de **Extracción de Datos**, **Transformación** y **Modelado**:

| Paso | Archivo | Objetivo Principal | Salida Generada |
| :--- | :--- | :--- | :--- |
| **I. Extracción Cruda** | `src/02_extraer_transacciones_maliciosas.py` | Obtener TXs de las **51 carteras maliciosas** desde el 1 de enero de 2025. | `datos/crudo/transacciones_maliciosas_crudo.json` |
| **II. Generación Control** | `src/03_obtener_carteras_legitimas.py` | Muestrear **50 carteras legítimas** (anti-límite de tasa) de bloques recientes. | `datos/crudo/carteras_legitimas.csv` |
| **III. Extracción Legítima** | `src/04_extraer_transacciones_legitimas.py` | Obtener TXs de las carteras de control (1.6M+ TXs). | `datos/crudo/transacciones_legitimas_crudo.json` |
| **IV. Ingeniería (Cuaderno)** | `cuadernos/01_Ingenieria_Caracteristicas.ipynb` | Consolidar 1.6M+ TXs en **101 perfiles** con **15 métricas** de comportamiento clave (ej. `out_in_ratio`, `avg_gas_price_gwei`). | `datos/intermedio/caracteristicas_extraidas.csv` |
| **V. Optimización (Cuaderno)** | `cuadernos/02_Reduccion_Dimensionalidad.ipynb` | Aplicar Scaler, **PCA (a 7 PCs)** y **LDA (a 1 componente)**. El PCA captura el 95.25% de la varianza. | `datos/procesado/conjunto_datos_entrenamiento.csv` |
| **VI. Modelado (Cuaderno)** | `cuadernos/03_Entrenamiento_Modelos_y_CV.ipynb` | Entrenar y comparar MLP, DT, RBF y GNB. Seleccionar el mejor modelo (MLP). | `modelos/MLP_(Perceptrón_Multicapa)_modelo.pkl` |
| **VII. Evaluación Final** | `cuadernos/04_Evaluacion_Final.ipynb` | Evaluar el MLP en el conjunto de prueba (**21 carteras**). | Reporte de Rendimiento (Recuperación 1.0000, FN=0). |

-----

## 📊 RESULTADOS CLAVE

El modelo final seleccionado, el **Perceptrón Multicapa (MLP)**, demostró un rendimiento óptimo en la prueba de generalización:

  * **Recuperación Final (Recall):** **$\mathbf{1.0000}$** (100% de detección de carteras maliciosas).
  * **Falsos Negativos (FN):** **0**. (Cero riesgo de omitir un ataque conocido en el conjunto de prueba).
  * **Precisión Final:** $0.9167$ (Solo 1 Falso Positivo).

-----

## 🧠 Algoritmos Utilizados (Énfasis y Función)

| Algoritmo | Utilidad y Función | Entrada/Salida |
| :--- | :--- | :--- |
| **Ingeniería de Características** | **Transformación de Datos.** Convierte los datos crudos transaccionales en **15 *features* agregadas**, permitiendo que los modelos de ML clasifiquen el comportamiento, no solo la transacción individual. | **Entrada:** TXs Crudas (1.6M+ registros). **Salida:** 101 perfiles de cartera (15 *features*). |
| **PCA** | **Reducción de Dimensionalidad Desupervisada.** Reduce el ruido y la correlación, consolidando las 15 *features* en **7 Componentes Principales (PCs)** para evitar el sobreajuste, manteniendo el 95% de la información. | **Entrada:** 15 *Features* escaladas. **Salida:** 7 PCs. |
| **LDA** | **Reducción de Dimensionalidad Supervisada.** Proyecta los datos para maximizar la separación entre las clases Maliciosa y Legítima. | **Entrada:** 7 PCs y la Etiqueta (Y). **Salida:** 1 Componente Discriminante (\\texttt{LDA\_1}). |
| **MLP (Modelo Elegido)** | **Clasificador de Caja Negra.** Red Neuronal que aprende relaciones no lineales complejas entre las **8 *features* finales** (7 PC + 1 LDA) para predecir si la cartera es maliciosa. | **Entrada:** 8 *Features* optimizadas. **Salida:** Clasificación binaria (1 o 0). |