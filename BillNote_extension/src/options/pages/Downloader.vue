<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import {
  getDownloaderCookieMeta,
  setDownloaderCookie,
  type DownloaderCookieMeta,
} from '~/logic/api'
import { type CookiePlatform, SUPPORTED_COOKIE_PLATFORMS, syncCookieToBackend } from '~/logic/cookies'
import { COOKIE_RULES } from '~/logic/cookieWhitelist'
import { PLATFORM_LABELS } from '~/logic/platform'

interface Row {
  manual: string
  busy: boolean
  meta: DownloaderCookieMeta | null
  status: { kind: 'ok' | 'err' | 'idle', text: string }
}

const rows = reactive<Record<string, Row>>({})
const refreshing = ref(false)
const syncingAll = ref(false)
const allStatus = ref('')

function ensureRow(p: string) {
  if (!rows[p])
    rows[p] = { manual: '', busy: false, meta: null, status: { kind: 'idle', text: '' } }
  return rows[p]
}

function formatUpdatedAt(value: string | null) {
  return value ? value.slice(0, 19).replace('T', ' ') : ''
}

async function refreshOne(p: CookiePlatform) {
  const r = ensureRow(p)
  try {
    r.meta = await getDownloaderCookieMeta(p)
  }
  catch (e) {
    r.status = { kind: 'err', text: `读取状态失败：${(e as Error).message}` }
  }
}

async function refreshAll() {
  refreshing.value = true
  await Promise.all(SUPPORTED_COOKIE_PLATFORMS.map(refreshOne))
  refreshing.value = false
}

async function syncFromBrowser(p: CookiePlatform) {
  const r = ensureRow(p)
  r.busy = true
  r.status = { kind: 'idle', text: '从浏览器读取并同步…' }
  const res = await syncCookieToBackend(p)
  r.status = res.ok
    ? { kind: 'ok', text: `已同步 ${res.count} 条 cookie ✓` }
    : { kind: 'err', text: res.error || '同步失败' }
  if (res.ok)
    await refreshOne(p)
  r.busy = false
  return res.ok
}

/** 顺序同步 5 个平台：未登录的平台不覆盖后端已有配置 */
async function syncAll() {
  syncingAll.value = true
  const okList: string[] = []
  const skipped: string[] = []
  for (const p of SUPPORTED_COOKIE_PLATFORMS) {
    const ok = await syncFromBrowser(p)
    if (ok) okList.push(PLATFORM_LABELS[p])
    else skipped.push(PLATFORM_LABELS[p])
  }
  allStatus.value = okList.length
    ? `已同步 ${okList.join('、')}${skipped.length ? `；${skipped.join('、')} 未登录或缺少关键字段，已保留原配置` : ''}`
    : '没有可同步的平台，请先在浏览器登录目标站点'
  syncingAll.value = false
}

async function saveManual(p: CookiePlatform) {
  const r = ensureRow(p)
  r.busy = true
  r.status = { kind: 'idle', text: '保存中…' }
  try {
    await setDownloaderCookie(p, r.manual.trim())
    r.manual = ''
    r.status = { kind: 'ok', text: '已保存 ✓' }
    await refreshOne(p)
  }
  catch (e) {
    r.status = { kind: 'err', text: `保存失败：${(e as Error).message}` }
  }
  finally {
    r.busy = false
  }
}

async function clearCookie(p: CookiePlatform) {
  const r = ensureRow(p)
  r.busy = true
  try {
    await setDownloaderCookie(p, '')
    r.manual = ''
    r.status = { kind: 'ok', text: '已清除该平台 Cookie' }
    await refreshOne(p)
  }
  catch (e) {
    r.status = { kind: 'err', text: `清除失败：${(e as Error).message}` }
  }
  finally {
    r.busy = false
  }
}

onMounted(() => {
  SUPPORTED_COOKIE_PLATFORMS.forEach(ensureRow)
  refreshAll()
})
</script>

<template>
  <div class="p-6 max-w-3xl">
    <div class="flex items-center justify-between mb-4">
      <div>
        <h1 class="text-xl font-bold">下载配置</h1>
        <p class="text-xs text-gray-500 mt-1">
          只按必要字段写入后端 (config/downloader.json)，页面不回显 Cookie 明文；下载时由对应 downloader 读取。
        </p>
      </div>
      <div class="flex items-center gap-2">
        <button class="btn-primary" :disabled="syncingAll" @click="syncAll">
          {{ syncingAll ? '同步中…' : '全部同步' }}
        </button>
        <button class="btn-secondary" :disabled="refreshing" @click="refreshAll">
          {{ refreshing ? '刷新中…' : '刷新' }}
        </button>
      </div>
    </div>

    <p v-if="allStatus" class="text-xs text-gray-600 mb-3">{{ allStatus }}</p>

    <section
      v-for="p in SUPPORTED_COOKIE_PLATFORMS"
      :key="p"
      class="section-card"
    >
      <div class="flex items-center justify-between">
        <h2 class="font-semibold">{{ PLATFORM_LABELS[p] }}</h2>
        <span
          v-if="rows[p]?.meta?.configured"
          class="tag bg-green-100 text-green-700"
        >已配置（{{ rows[p].meta.entry_count }} 项）</span>
        <span v-else class="tag bg-gray-100 text-gray-500">未配置</span>
      </div>

      <p class="text-xs text-gray-500 mt-1">
        <span v-if="rows[p]?.meta?.missing_required?.length" class="text-amber-700">
          缺 {{ rows[p].meta.missing_required.join('、') }}，请先在浏览器登录
        </span>
        <span v-else-if="COOKIE_RULES[p].required.length">
          关键字段：{{ COOKIE_RULES[p].required.join('、') }}
        </span>
        <span v-else>无强制关键字段</span>
        <span v-if="rows[p]?.meta?.updated_at" class="ml-2">
          · 更新于 {{ formatUpdatedAt(rows[p].meta.updated_at) }}
        </span>
      </p>

      <p class="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded p-2 mt-2">
        ⚠ 同步会把当前浏览器 {{ PLATFORM_LABELS[p] }} 登录 Cookie 中的必要字段写入后端，自动化访问可能触发平台风控。
        请确认风险，建议使用小号，且只在需要时手动点击同步，不会自动同步。
      </p>

      <textarea
        v-model="rows[p].manual"
        class="input font-mono text-xs h-16 resize-y mt-2"
        placeholder="仅在需要手工填写时输入 name=value; name=value（不会回显已保存的 Cookie）"
      />

      <div class="flex items-center gap-2 mt-2">
        <button class="btn-primary" :disabled="rows[p]?.busy || syncingAll" @click="syncFromBrowser(p)">
          {{ rows[p]?.busy ? '处理中…' : '从浏览器同步' }}
        </button>
        <button class="btn-secondary" :disabled="rows[p]?.busy || !rows[p]?.manual?.trim()" @click="saveManual(p)">
          手动保存
        </button>
        <button
          class="btn-secondary"
          :disabled="rows[p]?.busy || !rows[p]?.meta?.configured"
          @click="clearCookie(p)"
        >
          清除
        </button>
        <span
          v-if="rows[p]?.status?.text"
          class="text-xs"
          :class="{
            'text-green-700': rows[p].status.kind === 'ok',
            'text-red-600': rows[p].status.kind === 'err',
            'text-gray-500': rows[p].status.kind === 'idle',
          }"
        >{{ rows[p].status.text }}</span>
      </div>
    </section>
  </div>
</template>
