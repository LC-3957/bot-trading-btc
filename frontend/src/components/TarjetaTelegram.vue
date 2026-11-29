<script setup lang="ts">
import { ref } from 'vue'
import { api, type TelegramEstado } from '../api'

const props = defineProps<{ t: TelegramEstado | null; clave: string; ultimoAviso?: string | null }>()
const resultado = ref('')
const enviando = ref(false)

async function probar() {
  enviando.value = true; resultado.value = ''
  try { await api.telegramPrueba(props.clave); resultado.value = 'Mensaje de prueba enviado. Revisa Telegram.' }
  catch (e) { resultado.value = `No se envió: ${(e as Error).message}` }
  finally { enviando.value = false }
}
</script>

<template>
  <section class="panel">
    <h2>Avisos por Telegram</h2>
    <div class="fila"><span>Estado</span>
      <span :class="t?.configurado ? 'ok' : 'warn'">{{ !t ? '…' : t.configurado ? 'configurado' : 'sin configurar' }}</span></div>
    <div class="fila" v-if="t?.chat"><span>Chat</span><span class="num">{{ t.chat }}</span></div>
    <div class="fila" v-if="t?.configurado"><span>Avisa cuando</span><span>{{ t.avisar_mantener ? 'cada decisión' : 'COMPRAR o VENDER' }}</span></div>
    <div class="fila"><span>Último aviso</span>
      <span :class="ultimoAviso === 'enviado' ? 'ok' : ultimoAviso ? 'bad' : ''">{{ ultimoAviso ?? '—' }}</span></div>
    <p class="just">{{ t?.detalle }}</p>
    <button v-if="t?.configurado" :disabled="enviando" @click="probar">{{ enviando ? 'Enviando…' : 'Enviar mensaje de prueba' }}</button>
    <p class="just" v-if="resultado">{{ resultado }}</p>
  </section>
</template>
