import { defineComponent, nextTick, reactive, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../src/api/client'
import type { FieldKey, Fields, Task, Template } from '../src/api/types'
import LayoutEditor from '../src/components/LayoutEditor.vue'
import templateJson from '../../templates/poster-modern-v1.json'

vi.mock('../src/api/client', () => ({
  api: {
    layout: vi.fn(),
    saveLayout: vi.fn(),
  },
  errorText: (error: Error) => error.message,
}))

const template = templateJson as Template
const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T
const originalFields: Fields = {
  title: '秋日读书会',
  subtitle: '一起分享阅读故事',
  body: '带上一本喜欢的书。',
  time: '11月20日 14:00',
  location: '图书馆一楼',
  organizer: '校园阅读社',
}
const task = {
  id: 'task-layout-1',
  templateId: template.id,
  revision: 1,
} as Task

function mountEditor(imagePresent = false) {
  const Harness = defineComponent({
    components: { LayoutEditor },
    setup() {
      const fields = reactive<Fields>({ ...originalFields })
      const hasImage = ref(imagePresent)
      return {
        fields,
        task,
        hasImage,
        setImagePresent(value: boolean) { hasImage.value = value },
        setField(key: FieldKey, value: string) { fields[key] = value },
        setMainTime(event: Event) { fields.time = (event.target as HTMLInputElement).value },
        flush: async () => task,
      }
    },
    template: `
      <LayoutEditor
        :task="task"
        :fields="fields"
        :image-present="hasImage"
        :dirty="fields.title !== '秋日读书会'"
        :busy="false"
        :flush="flush"
        @field-change="setField"
      />
      <input class="main-form-time" :value="fields.time" @input="setMainTime" />
    `,
  })
  return mount(Harness)
}

describe('layout editor', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.layout).mockResolvedValue({
      revision: 1,
      document: clone(template),
      customized: false,
    })
    vi.mocked(api.saveLayout).mockImplementation(async (_id, payload) => {
      const document = clone(template)
      document.fields.title.align = payload.fields?.title?.align || 'left'
      return {
        task: { ...task, revision: 2 },
        document,
        customized: true,
      }
    })
  })

  it('edits text, undoes it, and saves style edits against the latest revision', async () => {
    const wrapper = mountEditor()
    await flushPromises()
    const details = wrapper.get('details')
    ;(details.element as HTMLDetailsElement).open = true

    await wrapper.get('#layout-text').setValue('新的标题')
    expect((wrapper.vm as unknown as { fields: Fields }).fields.title).toBe('新的标题')
    await wrapper.get('button[title^="撤销"]').trigger('click')
    expect((wrapper.vm as unknown as { fields: Fields }).fields.title).toBe('秋日读书会')

    await wrapper.get('#layout-text').setValue('新的标题')
    const center = wrapper.findAll('.segmented-control button').find(button => button.text() === '居中')!
    await center.trigger('click')
    await wrapper.get('.layout-save-actions .primary').trigger('click')
    await flushPromises()

    expect(api.saveLayout).toHaveBeenCalledWith('task-layout-1', {
      expectedRevision: 1,
      fields: {
        title: { align: 'center' },
      },
      imageSlot: undefined,
    })
    expect(wrapper.text()).toContain('文字与排版已保存')
    wrapper.unmount()
  })

  it('does not overwrite newer main-form content when undoing a style edit', async () => {
    const wrapper = mountEditor()
    await flushPromises()
    ;(wrapper.get('details').element as HTMLDetailsElement).open = true

    const center = wrapper.findAll('.segmented-control button').find(button => button.text() === '居中')!
    await center.trigger('click')
    await wrapper.get('.main-form-time').setValue('后来在主表单修改的新时间')
    await nextTick()

    await wrapper.get('button[title^="撤销"]').trigger('click')
    expect((wrapper.vm as unknown as { fields: Fields }).fields.time).toBe('后来在主表单修改的新时间')
    expect(wrapper.get('.layout-map-text').attributes('style')).toContain('text-align: left')

    await center.trigger('click')
    const shortcut = new KeyboardEvent('keydown', {
      key: 'z',
      ctrlKey: true,
      bubbles: true,
      cancelable: true,
    })
    wrapper.get('.main-form-time').element.dispatchEvent(shortcut)
    expect(shortcut.defaultPrevented).toBe(false)
    expect(wrapper.get('.layout-map-text').attributes('style')).toContain('text-align: center')
    wrapper.unmount()
  })

  it('uses the image-present body box in the editor map', async () => {
    const wrapper = mountEditor()
    await flushPromises()

    const bodyBox = wrapper.findAll('.layout-map-field')[2]
    expect(bodyBox.attributes('style')).toContain('top: 38.194')
    ;(wrapper.vm as unknown as { setImagePresent: (value: boolean) => void }).setImagePresent(true)
    await nextTick()
    expect(bodyBox.attributes('style')).toContain('top: 67.5%')
    expect(bodyBox.attributes('style')).not.toContain('top: 38.194')
    ;(wrapper.vm as unknown as { setImagePresent: (value: boolean) => void }).setImagePresent(false)
    await nextTick()
    expect(bodyBox.attributes('style')).toContain('top: 38.194')
    wrapper.unmount()
  })

  it('saves an image-present text position without replacing the image slot box', async () => {
    const wrapper = mountEditor(true)
    await flushPromises()
    await wrapper.get('#layout-object').setValue('body')
    const coordinates = wrapper.findAll('.layout-coordinates input')
    await coordinates[1].setValue('1000')
    await wrapper.get('.layout-save-actions .primary').trigger('click')
    await flushPromises()

    expect(api.saveLayout).toHaveBeenCalledWith('task-layout-1', {
      expectedRevision: 1,
      fields: {
        body: { box: { x: 88, y: 1000, width: 904, height: 190 } },
      },
      imageSlot: undefined,
    })
    wrapper.unmount()
  })
})
