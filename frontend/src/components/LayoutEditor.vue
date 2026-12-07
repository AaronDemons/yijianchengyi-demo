<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, errorText } from '../api/client'
import type { FieldKey, Fields, Task, Template } from '../api/types'
import { fieldKeys, fieldLabels } from '../api/types'
import type { FieldLayoutEdit, LayoutPatch, LayoutResult } from '../api/extensions'
import {
  appendHistory,
  constrainBox,
  redoHistory,
  undoHistory,
  type LayoutBox,
} from '../composables/layoutHistory'

interface LayoutSnapshot {
  document?: Template
  fieldValues?: Partial<Fields>
}

interface DragState {
  key: FieldKey | 'image'
  startX: number
  startY: number
  origin: LayoutBox
  snapshot: LayoutSnapshot
  moved: boolean
}

const props = withDefaults(defineProps<{
  task: Task
  fields: Fields
  busy: boolean
  flush: () => Promise<Task>
  imageUrl?: string
  imagePresent?: boolean
  dirty?: boolean
}>(), {
  imageUrl: '',
  imagePresent: false,
  dirty: false,
})

const emit = defineEmits<{
  saved: [result: LayoutResult]
  'field-change': [key: FieldKey, value: string]
}>()

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T
const document = ref<Template | null>(null)
const savedDocument = ref<Template | null>(null)
const selected = ref<FieldKey | 'image'>('title')
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const customized = ref(false)
const past = ref<LayoutSnapshot[]>([])
const future = ref<LayoutSnapshot[]>([])
const mapElement = ref<HTMLElement | null>(null)
const editorElement = ref<HTMLDetailsElement | null>(null)
const mapScale = ref(0.25)
const drag = ref<DragState | null>(null)
let sequence = 0
let resizeObserver: ResizeObserver | undefined

const currentField = computed(() =>
  document.value && selected.value !== 'image' ? document.value.fields[selected.value] : null,
)
const activeBox = computed(() => {
  if (!document.value) return null
  if (selected.value === 'image') return document.value.imageSlot.box
  return boxFor(selected.value)
})
const currentText = computed(() =>
  selected.value === 'image' ? '' : props.fields[selected.value],
)
const layoutChanged = computed(() =>
  !!document.value && !!savedDocument.value &&
  JSON.stringify(document.value) !== JSON.stringify(savedDocument.value),
)
const hasChanges = computed(() => layoutChanged.value || props.dirty)
const historyDisabled = computed(() => loading.value || saving.value || props.busy)

function boxFor(key: FieldKey): LayoutBox {
  if (!document.value) return { x: 0, y: 0, width: 1, height: 1 }
  return props.imagePresent
    ? document.value.fields[key].box
    : document.value.withoutImage[key] || document.value.fields[key].box
}

function captureDocument(): LayoutSnapshot | null {
  if (!document.value) return null
  return { document: clone(document.value) }
}

function captureText(key: FieldKey): LayoutSnapshot {
  return { fieldValues: { [key]: props.fields[key] } }
}

function captureCurrent(entry: LayoutSnapshot): LayoutSnapshot {
  const snapshot: LayoutSnapshot = {}
  if (entry.document && document.value) snapshot.document = clone(document.value)
  if (entry.fieldValues) {
    snapshot.fieldValues = {}
    for (const key of Object.keys(entry.fieldValues) as FieldKey[]) {
      snapshot.fieldValues[key] = props.fields[key]
    }
  }
  return snapshot
}

function record(before: LayoutSnapshot) {
  past.value = appendHistory(past.value, before)
  future.value = []
  notice.value = ''
}

function apply(snapshot: LayoutSnapshot) {
  if (snapshot.document) document.value = clone(snapshot.document)
  for (const [key, value] of Object.entries(snapshot.fieldValues || {}) as [FieldKey, string][]) {
    emit('field-change', key, value)
  }
}

function selectObject(key: FieldKey | 'image') {
  selected.value = key
  notice.value = ''
}

function limitText(value: string) {
  const maximum = currentField.value?.maxChars
  return maximum ? Array.from(value).slice(0, maximum).join('') : value
}

function updateText(event: Event) {
  if (selected.value === 'image' || !document.value) return
  const key = selected.value
  const value = limitText((event.target as HTMLTextAreaElement).value)
  if (value === props.fields[key]) return
  const snapshot = captureText(key)
  emit('field-change', key, value)
  record(snapshot)
}

function setFontSize(event: Event) {
  const field = currentField.value
  if (!field) return
  const value = Math.min(200, Math.max(12, Math.round(Number((event.target as HTMLInputElement).value))))
  if (!Number.isFinite(value) || value === field.fontSize) return
  const snapshot = captureDocument()
  if (!snapshot) return
  field.fontSize = value
  if (field.minFontSize > value) field.minFontSize = value
  record(snapshot)
}

function setMinFontSize(event: Event) {
  const field = currentField.value
  if (!field) return
  const value = Math.min(field.fontSize, Math.max(12, Math.round(Number((event.target as HTMLInputElement).value))))
  if (!Number.isFinite(value) || value === field.minFontSize) return
  const snapshot = captureDocument()
  if (!snapshot) return
  field.minFontSize = value
  record(snapshot)
}

function setFontWeight(weight: 400 | 700) {
  const field = currentField.value
  if (!field || field.fontWeight === weight) return
  const snapshot = captureDocument()
  if (!snapshot) return
  field.fontWeight = weight
  record(snapshot)
}

function setColor(event: Event) {
  const field = currentField.value
  if (!field) return
  const value = (event.target as HTMLInputElement).value
  if (!/^#[0-9a-fA-F]{6}$/.test(value) || value === field.color) return
  const snapshot = captureDocument()
  if (!snapshot) return
  field.color = value.toLowerCase()
  record(snapshot)
}

function setAlign(align: 'left' | 'center' | 'right') {
  const field = currentField.value
  if (!field || field.align === align) return
  const snapshot = captureDocument()
  if (!snapshot) return
  field.align = align
  record(snapshot)
}

function applyActiveBox(next: LayoutBox) {
  if (!document.value || selected.value === 'image') return
  const key = selected.value
  document.value.fields[key].box = next
  document.value.withoutImage[key] = { ...next }
}

function updateBox(key: keyof LayoutBox, event: Event) {
  if (!document.value || !activeBox.value) return
  const value = Number((event.target as HTMLInputElement).value)
  const next = constrainBox(activeBox.value, document.value.canvas, key, value)
  if (next[key] === activeBox.value[key]) return
  const snapshot = captureDocument()
  if (!snapshot) return
  if (selected.value === 'image') document.value.imageSlot.box = next
  else applyActiveBox(next)
  record(snapshot)
}

function setImageFit(event: Event) {
  if (!document.value) return
  const value = (event.target as HTMLSelectElement).value as 'cover' | 'contain'
  if (value === document.value.imageSlot.fit) return
  const snapshot = captureDocument()
  if (!snapshot) return
  document.value.imageSlot.fit = value
  record(snapshot)
}

function startDrag(event: PointerEvent, key: FieldKey | 'image') {
  if (historyDisabled.value || event.button !== 0 || !document.value) return
  event.preventDefault()
  selectObject(key)
  const snapshot = captureDocument()
  if (!snapshot) return
  drag.value = {
    key,
    startX: event.clientX,
    startY: event.clientY,
    origin: { ...(key === 'image' ? document.value.imageSlot.box : boxFor(key)) },
    snapshot,
    moved: false,
  }
}

function moveDrag(event: PointerEvent) {
  const state = drag.value
  const canvas = document.value?.canvas
  const map = mapElement.value
  if (!state || !canvas || !map) return
  if (!state.moved) {
    if (Math.hypot(event.clientX - state.startX, event.clientY - state.startY) < 3) return
    state.moved = true
    record(state.snapshot)
  }
  const bounds = map.getBoundingClientRect()
  if (!bounds.width || !bounds.height) return
  const next = {
    ...state.origin,
    x: state.origin.x + Math.round((event.clientX - state.startX) * canvas.width / bounds.width),
    y: state.origin.y + Math.round((event.clientY - state.startY) * canvas.height / bounds.height),
  }
  next.x = Math.min(canvas.width - next.width, Math.max(0, next.x))
  next.y = Math.min(canvas.height - next.height, Math.max(0, next.y))
  if (state.key === 'image' && document.value) document.value.imageSlot.box = next
  else {
    selected.value = state.key
    applyActiveBox(next)
  }
}

function endDrag() {
  drag.value = null
}

function undo() {
  if (historyDisabled.value) return
  const entry = past.value[past.value.length - 1]
  if (!entry) return
  const current = captureCurrent(entry)
  const result = undoHistory(past.value, future.value, current)
  if (!result) return
  past.value = result.past
  future.value = result.future
  apply(result.value)
  notice.value = '已撤销上一步调整。'
}

function redo() {
  if (historyDisabled.value) return
  const entry = future.value[0]
  if (!entry) return
  const current = captureCurrent(entry)
  const result = redoHistory(past.value, future.value, current)
  if (!result) return
  past.value = result.past
  future.value = result.future
  apply(result.value)
  notice.value = '已恢复下一步调整。'
}

function onKeydown(event: KeyboardEvent) {
  if (
    !editorElement.value?.open ||
    historyDisabled.value ||
    !(event.ctrlKey || event.metaKey) ||
    !(event.target instanceof Node) ||
    !editorElement.value.contains(event.target)
  ) return
  const key = event.key.toLowerCase()
  if (key === 'z') {
    event.preventDefault()
    if (event.shiftKey) redo()
    else undo()
  } else if (key === 'y') {
    event.preventDefault()
    redo()
  }
}

async function load() {
  const current = ++sequence
  loading.value = true
  error.value = ''
  notice.value = ''
  try {
    const result = await api.layout(props.task.id)
    if (current !== sequence) return
    document.value = result.document
    savedDocument.value = clone(result.document)
    customized.value = result.customized
    past.value = []
    future.value = []
    selected.value = 'title'
    await nextTick()
    observeMap()
  } catch (cause) {
    error.value = errorText(cause)
  } finally {
    if (current === sequence) loading.value = false
  }
}

function changedFieldLayouts(): NonNullable<LayoutPatch['fields']> {
  const result: NonNullable<LayoutPatch['fields']> = {}
  if (!document.value || !savedDocument.value) return result
  for (const key of fieldKeys) {
    const field = document.value.fields[key]
    const saved = savedDocument.value.fields[key]
    const edit: FieldLayoutEdit = {}
    if (field.fontSize !== saved.fontSize) edit.fontSize = field.fontSize
    if (field.minFontSize !== saved.minFontSize) edit.minFontSize = field.minFontSize
    if (field.fontWeight !== saved.fontWeight) edit.fontWeight = field.fontWeight
    if (field.color !== saved.color) edit.color = field.color
    if (field.align !== saved.align) edit.align = field.align
    if (JSON.stringify(field.box) !== JSON.stringify(saved.box)) edit.box = { ...field.box }
    if (Object.keys(edit).length) result[key] = edit
  }
  return result
}

async function save(reset = false) {
  if (!document.value || saving.value) return
  saving.value = true
  error.value = ''
  notice.value = ''
  try {
    const latest = await props.flush()
    const fields = changedFieldLayouts()
    const imageSlot = !reset && savedDocument.value &&
      (document.value.imageSlot.fit !== savedDocument.value.imageSlot.fit ||
        JSON.stringify(document.value.imageSlot.box) !== JSON.stringify(savedDocument.value.imageSlot.box))
      ? { fit: document.value.imageSlot.fit, box: { ...document.value.imageSlot.box } }
      : undefined
    const payload: LayoutPatch = reset
      ? { expectedRevision: latest.revision, reset: true }
      : { expectedRevision: latest.revision, fields, imageSlot }
    const result = await api.saveLayout(latest.id, payload)
    document.value = result.document
    savedDocument.value = clone(result.document)
    customized.value = result.customized
    past.value = []
    future.value = []
    notice.value = reset ? '已恢复模板默认样式，文字内容保持不变。' : '文字与排版已保存；请重新生成预览后再导出。'
    emit('saved', result)
  } catch (cause) {
    error.value = errorText(cause)
  } finally {
    saving.value = false
  }
}

function observeMap() {
  resizeObserver?.disconnect()
  if (!mapElement.value) return
  updateMapScale()
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(updateMapScale)
    resizeObserver.observe(mapElement.value)
  }
}

function updateMapScale() {
  if (!mapElement.value || !document.value) return
  mapScale.value = mapElement.value.clientWidth / document.value.canvas.width
}

function mapBoxStyle(key: FieldKey | 'image') {
  if (!document.value) return {}
  const box = key === 'image' ? document.value.imageSlot.box : boxFor(key)
  const canvas = document.value.canvas
  return {
    left: `${box.x / canvas.width * 100}%`,
    top: `${box.y / canvas.height * 100}%`,
    width: `${box.width / canvas.width * 100}%`,
    height: `${box.height / canvas.height * 100}%`,
  }
}

function mapTextStyle(key: FieldKey) {
  const field = document.value?.fields[key]
  if (!field) return {}
  return {
    color: field.color,
    fontSize: `${Math.max(5, field.fontSize * mapScale.value)}px`,
    fontWeight: String(field.fontWeight),
    lineHeight: String(field.lineHeight),
    textAlign: field.align,
  }
}

function mapDecorationStyle(decoration: Template['decorations'][number]) {
  if (!document.value) return {}
  const box = decoration.box
  const canvas = document.value.canvas
  return {
    left: `${box.x / canvas.width * 100}%`,
    top: `${box.y / canvas.height * 100}%`,
    width: `${box.width / canvas.width * 100}%`,
    height: `${box.height / canvas.height * 100}%`,
    background: decoration.fill,
    opacity: String(decoration.opacity),
    borderRadius: decoration.shape === 'ellipse' ? '50%' : `${decoration.radius || 0}px`,
  }
}

const imageStyle = computed(() => ({
  backgroundImage: props.imagePresent && props.imageUrl ? `url("${props.imageUrl}")` : '',
}))

watch(() => [props.task.id, props.task.templateId], load, { immediate: true })
watch(mapElement, observeMap)
onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('pointermove', moveDrag)
  window.addEventListener('pointerup', endDrag)
  window.addEventListener('pointercancel', endDrag)
})
onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('pointermove', moveDrag)
  window.removeEventListener('pointerup', endDrag)
  window.removeEventListener('pointercancel', endDrag)
})
</script>

<template>
  <details ref="editorElement" class="layout-editor">
    <summary>
      调整文字与图片排版
      <span v-if="customized || layoutChanged || dirty" class="recommend-badge">有修改</span>
    </summary>
    <div class="layout-editor-body">
      <p class="field-help">可直接改字、调样式或在区域图上拖动。保存会使旧预览失效，重新生成后再导出。</p>
      <div v-if="loading" class="inline-notice">正在读取排版…</div>
      <div v-if="error" class="error-card" role="alert">
        {{ error }}
        <button class="text-button" @click="load">重新读取</button>
      </div>
      <div v-if="notice" class="layout-notice" role="status">{{ notice }}</div>
      <fieldset v-if="document" :disabled="busy || saving || loading">
        <div class="layout-toolbar">
          <div class="layout-history">
            <button class="layout-tool-button" type="button" :disabled="!past.length || historyDisabled" title="撤销（Ctrl+Z）" @click="undo">↶ 撤销</button>
            <button class="layout-tool-button" type="button" :disabled="!future.length || historyDisabled" title="恢复（Ctrl+Shift+Z）" @click="redo">↷ 恢复</button>
          </div>
          <span>{{ customized ? '当前使用自定义排版' : '当前使用模板默认排版' }}</span>
        </div>

        <label class="field-label" for="layout-object">编辑对象</label>
        <select id="layout-object" v-model="selected">
          <option v-for="key in fieldKeys" :key="key" :value="key">{{ fieldLabels[key] }}</option>
          <option value="image">图片区域</option>
        </select>

        <div
          ref="mapElement"
          class="layout-map"
          :style="{ aspectRatio: document.canvas.width + '/' + document.canvas.height, background: document.canvas.background }"
          aria-label="可拖动排版区域"
        >
          <div
            v-for="(decoration, index) in document.decorations"
            :key="'decoration-' + index"
            class="layout-decoration"
            :style="mapDecorationStyle(decoration)"
          />
          <button
            type="button"
            class="image-map-box"
            :class="{ selected: selected === 'image', empty: !imagePresent }"
            :style="{ ...mapBoxStyle('image'), ...imageStyle, backgroundSize: document.imageSlot.fit }"
            @pointerdown="startDrag($event, 'image')"
            @click="selectObject('image')"
          >
            <span class="layout-map-label">{{ imagePresent ? '拖动图片' : '图片区域（暂无图片）' }}</span>
          </button>
          <button
            v-for="key in fieldKeys"
            :key="key"
            type="button"
            class="layout-map-field"
            :class="{ selected: selected === key, empty: !fields[key] }"
            :style="mapBoxStyle(key)"
            @pointerdown="startDrag($event, key)"
            @click="selectObject(key)"
          >
            <span class="layout-map-text" :style="mapTextStyle(key)">{{ fields[key] || fieldLabels[key] + '（空）' }}</span>
          </button>
        </div>
        <p class="field-help layout-drag-help">按住文字或图片区域拖动即可改变位置；坐标会限制在画布内。</p>

        <template v-if="currentField">
          <div class="layout-content-editor">
            <label class="field-label" for="layout-text">
              {{ fieldLabels[selected as FieldKey] }}内容
              <span class="field-counter">{{ Array.from(currentText).length }} / {{ currentField.maxChars }}</span>
            </label>
            <textarea
              id="layout-text"
              :value="currentText"
              :rows="selected === 'body' ? 4 : 2"
              :maxlength="currentField.maxChars"
              @input="updateText"
            />
          </div>

          <div class="layout-style-row">
            <div class="layout-align-control">
              <span>对齐</span>
              <div class="segmented-control" role="group" aria-label="文字对齐方式">
                <button type="button" :class="{ active: currentField.align === 'left' }" @click="setAlign('left')">左对齐</button>
                <button type="button" :class="{ active: currentField.align === 'center' }" @click="setAlign('center')">居中</button>
                <button type="button" :class="{ active: currentField.align === 'right' }" @click="setAlign('right')">右对齐</button>
              </div>
            </div>
            <div class="layout-weight-control">
              <span>字重</span>
              <div class="segmented-control">
                <button type="button" :class="{ active: currentField.fontWeight === 400 }" @click="setFontWeight(400)">常规</button>
                <button type="button" :class="{ active: currentField.fontWeight === 700 }" @click="setFontWeight(700)">加粗</button>
              </div>
            </div>
          </div>

          <div class="layout-values">
            <label>
              字号
              <input :value="currentField.fontSize" type="number" min="12" max="200" @input="setFontSize" />
            </label>
            <label>
              最小字号
              <input :value="currentField.minFontSize" type="number" min="12" :max="currentField.fontSize" @input="setMinFontSize" />
            </label>
            <label>
              文字颜色
              <span class="color-input-wrap">
                <input :value="currentField.color" type="color" @input="setColor" />
                <code>{{ currentField.color.toUpperCase() }}</code>
              </span>
            </label>
          </div>
          <input
            class="layout-size-range"
            type="range"
            min="12"
            max="200"
            step="1"
            :value="currentField.fontSize"
            aria-label="拖动调整字号"
            @input="setFontSize"
          />
        </template>

        <template v-else>
          <label class="field-label">图片适配</label>
          <select :value="document.imageSlot.fit" @change="setImageFit">
            <option value="cover">等比裁剪填充</option>
            <option value="contain">等比完整留白</option>
          </select>
          <p v-if="!imagePresent" class="field-help">当前作品还没有图片；添加图片后可在这里调整显示位置。</p>
        </template>

        <div v-if="activeBox" class="layout-values layout-coordinates">
          <label v-for="(label, key) in { x: 'X 坐标', y: 'Y 坐标', width: '区域宽度', height: '区域高度' }" :key="key">
            {{ label }}
            <input
              :value="activeBox[key]"
              type="number"
              :min="key === 'x' || key === 'y' ? 0 : 1"
              :max="key === 'x' || key === 'width' ? document.canvas.width : document.canvas.height"
              @input="updateBox(key, $event)"
            />
          </label>
        </div>

        <div class="inline-actions layout-save-actions">
          <button type="button" class="button primary compact" :disabled="!hasChanges || saving" @click="save(false)">
            {{ saving ? '正在保存…' : '保存文字与排版' }}
          </button>
          <button type="button" class="text-button" :disabled="(!customized && !layoutChanged) || saving" @click="save(true)">
            恢复模板样式
          </button>
        </div>
        <p class="field-help layout-shortcut-help">撤销/恢复快捷键：Ctrl+Z、Ctrl+Shift+Z（macOS 使用 ⌘）。</p>
      </fieldset>
    </div>
  </details>
</template>
