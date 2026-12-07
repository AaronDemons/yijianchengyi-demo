<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { community } from '../api/community'
import type { CommunityPublication } from '../api/community'
import { ApiError, ensureSession, errorText } from '../api/client'
import { styleLabels } from '../api/types'
import type { TemplateSummary } from '../api/types'
import { workspace } from '../api/workspace'

const router = useRouter()
const query = ref('')
const scenario = ref<TemplateSummary['scenario'] | ''>('')
const style = ref<TemplateSummary['style'] | ''>('')
let filters = { q: query.value, scenario: scenario.value, style: style.value }
const limit = 12
const offset = ref(0)
const total = ref(0)
const items = ref<CommunityPublication[]>([])
const listLoading = ref(false)
const listError = ref('')
let listRequest: AbortController | undefined
let requestedOffset = 0

const dialog = ref<HTMLDialogElement>()
const selected = ref<CommunityPublication>()
const detail = ref<CommunityPublication>()
const detailLoading = ref(false)
const detailError = ref('')
const copyError = ref('')
const loginRequired = ref(false)
const copying = ref(false)
let detailRequest: AbortController | undefined
const copyAttempts = new Map<string, { name: string; key: string }>()

function scenarioLabel(value: TemplateSummary['scenario']) {
  return value === 'poster' ? '海报' : '公众号配图'
}

async function loadList(nextOffset = 0) {
  requestedOffset = nextOffset
  listRequest?.abort()
  const controller = new AbortController()
  listRequest = controller
  listLoading.value = true
  listError.value = ''
  try {
    const page = await community.list(filters, nextOffset, limit, controller.signal)
    if (controller.signal.aborted) return
    items.value = page.items
    total.value = page.total
    offset.value = nextOffset
  } catch (cause) {
    if (!controller.signal.aborted) listError.value = errorText(cause)
  } finally {
    if (!controller.signal.aborted) listLoading.value = false
  }
}

function search() {
  filters = { q: query.value.trim(), scenario: scenario.value, style: style.value }
  void loadList()
}

function reset() {
  query.value = ''; scenario.value = ''; style.value = ''
  search()
}

async function loadDetail() {
  if (!selected.value) return
  detailRequest?.abort()
  const controller = new AbortController()
  detailRequest = controller
  detailLoading.value = true
  detailError.value = ''
  copyError.value = ''
  loginRequired.value = false
  detail.value = undefined
  try {
    const publication = await community.detail(selected.value.id, controller.signal)
    if (!controller.signal.aborted) detail.value = publication
  } catch (cause) {
    if (!controller.signal.aborted) detailError.value = errorText(cause)
  } finally {
    if (!controller.signal.aborted) detailLoading.value = false
  }
}

function open(item: CommunityPublication) {
  selected.value = item
  dialog.value?.showModal()
  void loadDetail()
}

function close() {
  detailRequest?.abort()
}

async function copy() {
  const item = detail.value
  if (!item || item.copyPolicy !== 'members' || copying.value) return
  copying.value = true
  copyError.value = ''
  loginRequired.value = false
  try {
    await ensureSession()
    const identity = await workspace.me()
    if (!identity.account) {
      loginRequired.value = true
      return
    }
    let attempt = copyAttempts.get(item.id)
    if (!attempt) {
      attempt = { name: item.name.slice(0, 56) + '（副本）', key: crypto.randomUUID() }
      copyAttempts.set(item.id, attempt)
    }
    const result = await community.copy(item.id, attempt.name, attempt.key)
    await router.push({ name: 'TemplateWorkbench', query: { draftId: result.id } })
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === 401) {
      loginRequired.value = true
    } else {
      copyError.value = errorText(cause)
      if (cause instanceof ApiError && cause.status === 403 && cause.code === 'COPY_FORBIDDEN') {
        detail.value = { ...item, copyPolicy: 'view_only' }
      }
    }
  } finally {
    copying.value = false
  }
}

onMounted(() => { void loadList() })
onBeforeUnmount(() => { listRequest?.abort(); close() })
</script>

<template>
  <section class="community">
    <header class="community-intro">
      <h1>模板社区</h1>
      <p>浏览已发布的模板，查看来源，或复制到自己的模板工作台。</p>
    </header>

    <form class="community-filters" aria-label="筛选模板" @submit.prevent="search">
      <label>搜索模板<input v-model="query" type="search" maxlength="100" placeholder="输入模板名称或发布者"></label>
      <label>作品类型
        <select v-model="scenario">
          <option value="">全部类型</option>
          <option value="poster">海报</option>
          <option value="article_image">公众号配图</option>
        </select>
      </label>
      <label>设计风格
        <select v-model="style">
          <option value="">全部风格</option>
          <option v-for="(label, value) in styleLabels" :key="value" :value="value">{{ label }}</option>
        </select>
      </label>
      <button class="button primary">查找模板</button>
    </form>

    <p v-if="listLoading" role="status">正在加载模板…</p>
    <div v-else-if="listError" class="community-state" role="alert">
      <p>{{ listError }}</p>
      <button class="button outline" @click="loadList(requestedOffset)">重试加载</button>
    </div>
    <div v-else-if="!items.length" class="community-state">
      <p>没有匹配的模板。</p>
      <button class="button outline" @click="reset">清除筛选</button>
    </div>
    <template v-else>
      <p role="status">共 {{ total }} 张模板</p>
      <div class="community-grid">
        <button v-for="item in items" :key="item.id" class="community-card" @click="open(item)">
          <img :src="item.thumbnailUrl" alt="" loading="lazy">
          <strong>{{ item.name }}</strong>
          <span>{{ scenarioLabel(item.scenario) }} · {{ styleLabels[item.style] }}</span>
          <span v-if="item.publisherDisplayName">{{ item.publisherDisplayName }}</span>
        </button>
      </div>
      <nav v-if="total > limit || offset > 0" class="community-actions" aria-label="社区分页">
        <button class="button outline" :disabled="offset === 0" @click="loadList(offset - limit)">上一页</button>
        <span>第 {{ offset / limit + 1 }} 页</span>
        <button class="button outline" :disabled="offset + limit >= total" @click="loadList(offset + limit)">下一页</button>
      </nav>
    </template>

    <dialog ref="dialog" class="community-dialog" aria-labelledby="community-detail-title"
      @close="close" @cancel="copying && $event.preventDefault()">
      <h2 id="community-detail-title">{{ selected?.name }}</h2>
      <p v-if="detailLoading" role="status">正在加载模板详情…</p>
      <div v-else-if="detailError" role="alert">
        <p>{{ detailError }}</p>
        <button class="button outline" @click="loadDetail">重试详情</button>
      </div>
      <template v-else-if="detail">
        <img :src="detail.thumbnailUrl" :alt="detail.name + '预览'">
        <dl>
          <dt>发布者</dt><dd>{{ detail.publisherDisplayName || '暂无公开署名' }}</dd>
          <dt>发布版本</dt><dd>v{{ detail.version }}</dd>
          <dt>类型和风格</dt><dd>{{ scenarioLabel(detail.scenario) }} · {{ styleLabels[detail.style] }}</dd>
        </dl>
        <p v-if="detail.copyPolicy === 'view_only'">发布者仅开放浏览。</p>
        <p v-else-if="!detail.copyPolicy">当前服务尚未提供此模板的社区复制权限。</p>
        <p v-if="copyError" role="alert">{{ copyError }}</p>
        <p v-if="loginRequired" role="status">请先<RouterLink to="/account">登录账号</RouterLink>再复制。</p>
      </template>
      <div class="community-actions">
        <button v-if="detail?.copyPolicy === 'members'" class="button primary" :disabled="copying" @click="copy">
          {{ copying ? '正在复制…' : copyError ? '重试复制' : '复制到我的工作台' }}
        </button>
        <button class="button outline" autofocus :disabled="copying" @click="dialog?.close()">返回列表</button>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.community { max-width: 1160px; margin: auto; padding: 40px 24px 56px; }
.community-intro { margin-bottom: 24px; }
.community-intro h1 { margin: 0 0 8px; }
.community-intro p { margin: 0; }
.community-filters { display: flex; flex-wrap: wrap; align-items: end; gap: 12px; margin-bottom: 20px; }
.community-filters label { display: grid; gap: 4px; }
.community-filters label:first-child { flex: 1 1 220px; }
.community-filters input, .community-filters select { width: 100%; min-height: 42px; padding: 8px 12px; border: 1px solid #9eac9f; border-radius: 8px; background: #fff; font: inherit; }
.community-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr)); gap: 16px; }
.community-card { display: grid; gap: 6px; min-width: 0; padding: 12px; color: inherit; border: 1px solid #dce4d9; border-radius: 12px; background: #fff; text-align: left; font: inherit; cursor: pointer; }
.community-card:hover { border-color: #63806d; }
.community-card img { display: block; width: 100%; height: 200px; object-fit: contain; background: #f2f4ec; border-radius: 6px; }
.community-card span { font-size: .88rem; color: #475b4e; }
.community-state { padding: 24px; border: 1px solid #dce4d9; border-radius: 12px; }
.community-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 16px; }
.community-dialog { width: min(520px, calc(100% - 32px)); max-height: 88dvh; padding: 20px; border: 1px solid #dce4d9; border-radius: 12px; background: #fff; color: inherit; }
.community-dialog::backdrop { background: #172a21b3; }
.community-dialog h2 { margin-top: 0; }
.community-dialog img { width: 100%; max-height: 240px; object-fit: contain; background: #f2f4ec; }
.community-dialog dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 16px; }
.community-dialog dd { margin: 0; }
.community-dialog a { text-decoration: underline; }
</style>
