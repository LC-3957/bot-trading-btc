// Cliente de la API del bot. La clave se escribe en la interfaz y se guarda solo en esta
// pestaña (sessionStorage); nunca va en el código ni en variables de Vite.

export interface Cartera {
  efectivo: number; cantidad: number; precio_entrada: number; posicion: number; dia: string
  stop: number; objetivo: number; fecha_entrada: string; racha: number; pico: number; bloqueado: boolean; motivo_bloqueo: string
}
export interface Ultimo {
  creado: string; fecha_vela: string; precio_ejecucion: number
  contexto: { pronostico: number; dist_sma20: number; vol20: number; cierre: number; rsi14: number | null
    macd_hist: number | null; bb_pct_b: number | null; atr14: number | null; atr14_pct: number | null; dist_vwap: number | null }
  senal: string; razon_senal: string; confianza: number | null; prompt_version: string
  stop: number | null; objetivo: number | null; tamano: string | null; pnl: number | null
  propuesta: string | null; justificacion: string | null; latencia_s: number | null; mexc_prueba?: string | null
  telegram?: string | null
  accion_final: string; aprobada: boolean; motivo: string
}
export interface Estado {
  version: string; modo: string; estado: 'DETENIDO' | 'CORRIENDO' | 'PAUSADO'; simbolo: string; intervalo: string
  modelo: { nombre: string; cargado: boolean; meta: Record<string, unknown> }
  llm: { modelo: string; local: boolean }
  cartera: Cartera; patrimonio: number; capital_inicial: number
  riesgo: { exposicion_max: number; perdida_diaria_max: number; antiguedad_max_h: number; costo: number; deslizamiento: number
    sl_atr: number; tp_atr: number; max_dias: number; riesgo_operacion: number; tope_posicion: number; drawdown_max: number
    racha_max: number; confianza_min: number; rsi_sobrecompra: number }
  prompt_version: string
  ultimo: Ultimo | null
}
export interface Decision {
  id: number; fecha_vela: string; creado: string; pronostico: number; accion_propuesta: string | null
  senal: string | null; confianza: number | null
  justificacion: string | null; accion_final: string; aprobada: number; motivo: string; latencia_s: number | null
}
export interface ErrorBot { id: number; creado: string; etapa: string; tipo: string; mensaje: string }
export type Origen = 'vivo' | 'replay'
export interface Metricas {
  ciclos: number; latencia_media: number | null; latencia_max: number | null; sin_propuesta_valida: number | null
  rechazadas: number | null; pct_rechazadas: number | null; operaciones: number; errores: number
}
export interface FilaComparacion {
  estrategia: string; rendimiento_neto: number; max_drawdown: number | null; operaciones: number | null
  operaciones_cerradas?: number; win_rate: number | null; win_rate_ic95?: [number, number] | null; expectativa?: number | null
  profit_factor?: number | null; rr_neto?: number | null; acierto_equilibrio?: number | null; sharpe?: number | null
  percentil_5?: number; percentil_95?: number
  patrimonio_final?: number; latencia_media_s?: number | null; rechazadas?: number; propuestas_invalidas?: number
}
export interface Comparacion {
  periodo: [string, string] | null; ciclos: number; costo?: number; deslizamiento?: number; umbral_modelo?: number
  estrategias: FilaComparacion[]; p_valor_azar?: number; diferencia_backtest_paper?: number | null
}
export interface VelaG { fecha: string; open: number; high: number; low: number; close: number }
export interface OrdenG { id: number; fecha_vela: string; accion: 'COMPRAR' | 'VENDER'; precio: number; cantidad: number }
export interface Grafica {
  velas: VelaG[]; ordenes: OrdenG[]
  indicadores?: { bb_media: (number | null)[]; bb_sup: (number | null)[]; bb_inf: (number | null)[]; rsi14: (number | null)[] }
  niveles?: { stop: number; objetivo: number; entrada: number } | null
}
export interface Bitacora { ok: boolean; registros: number; detalle: string; roto_en?: number }
export interface CuentaMEXC {
  configurada: boolean; conectada: boolean; clave?: string; detalle: string
  puede_operar?: boolean; permisos?: string[]; saldos?: { activo: string; libre: number; bloqueado: number }[]
}

export interface TelegramEstado { configurado: boolean; chat?: string; avisar_mantener?: boolean; detalle: string }

const CLAVE = 'bot_api_key'

export function leerClave(): string {
  try { return sessionStorage.getItem(CLAVE) ?? '' } catch { return '' }
}
export function guardarClave(v: string): void {
  try { sessionStorage.setItem(CLAVE, v) } catch { /* sin almacenamiento: se usa solo en memoria */ }
}

export class ApiError extends Error {
  constructor(public status: number, mensaje: string) { super(mensaje) }
}

async function pedir<T>(ruta: string, clave: string, metodo = 'GET'): Promise<T> {
  let r: Response
  try {
    r = await fetch(`/api${ruta}`, { method: metodo, headers: { 'X-API-Key': clave } })
  } catch {
    throw new ApiError(0, 'El backend no responde en 127.0.0.1:8000')
  }
  if (!r.ok) {
    const cuerpo = await r.json().catch(() => ({}))
    throw new ApiError(r.status, cuerpo.detail ?? `Error ${r.status}`)
  }
  return r.json() as Promise<T>
}

export async function descargarCsv(clave: string, tabla: string, origen: Origen): Promise<void> {
  const r = await fetch(`/api/exportar/${tabla}?origen=${origen}`, { headers: { 'X-API-Key': clave } })
  if (!r.ok) throw new ApiError(r.status, `No se pudo exportar ${tabla}`)
  const url = URL.createObjectURL(await r.blob())
  const a = document.createElement('a')
  a.href = url; a.download = `${tabla}_${origen}.csv`; a.click()
  URL.revokeObjectURL(url)
}

export const api = {
  estado: (k: string) => pedir<Estado>('/estado', k),
  decisiones: (k: string, o: Origen) => pedir<Decision[]>(`/decisiones?n=30&origen=${o}`, k),
  errores: (k: string, o: Origen) => pedir<ErrorBot[]>(`/errores?n=10&origen=${o}`, k),
  metricas: (k: string, o: Origen) => pedir<Metricas>(`/metricas?origen=${o}`, k),
  comparacion: (k: string, o: Origen) => pedir<Comparacion>(`/comparacion?origen=${o}`, k),
  mexc: (k: string) => pedir<CuentaMEXC>('/mexc', k),
  telegram: (k: string) => pedir<TelegramEstado>('/telegram', k),
  telegramPrueba: (k: string) => pedir<{ enviado: boolean }>('/telegram/prueba', k, 'POST'),
  grafica: (k: string, o: Origen) => pedir<Grafica>(`/grafica?origen=${o}&n=120`, k),
  control: (k: string, accion: 'iniciar' | 'pausar' | 'detener' | 'rearmar' | 'bloquear') =>
    pedir<{ estado: string }>(`/control/${accion}`, k, 'POST'),
  bitacora: (k: string, o: Origen) => pedir<Bitacora>(`/bitacora/verificar?origen=${o}`, k),
  ciclo: (k: string) => pedir<Record<string, unknown>>('/ciclo', k, 'POST'),
}
