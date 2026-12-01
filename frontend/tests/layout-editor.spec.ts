import { defineComponent, reactive } from 'vue'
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

function mountEditor() {
  const Harness = defineComponent({
    components: { LayoutEditor },
    setup() {
      const fields = reactive<Fields>({ ...originalFields })
      return {
        fields,
        task,
        setField(key: FieldKey, value: string) { fields[key] = value },
        replaceFields(next: Fields) { Object.assign(fields, next) },
        flush: async () => task,
      }
    },
    template: `
      <LayoutEditor
        :task="task"
        :fields="fields"
        :dirty="fields.title !== '秋日读书会'"
        :busy="false"
        :flush="flush"
        @field-change="setField"
        @fields-replace="replaceFields"
      />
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
  })
})
