import { request } from './client'
import type { Template, TemplateSummary } from './types'
import type { Publication, TemplateDraft } from './workbench'

export type CommunityPublication = Publication & {
  publisherDisplayName?: string
  copyPolicy?: 'members' | 'view_only'
}
type Filters = {
  q: string
  scenario: TemplateSummary['scenario'] | ''
  style: TemplateSummary['style'] | ''
}
const publications = '/api/v2/published-templates'

export const community = {
  list(filters: Filters, offset: number, limit: number, signal?: AbortSignal) {
    const query = new URLSearchParams({ offset: String(offset), limit: String(limit) })
    for (const [name, value] of Object.entries(filters)) {
      if (value) query.set(name, value)
    }
    return request<{ items: CommunityPublication[]; total: number }>(publications + '?' + query, { signal })
  },
  detail(id: string, signal?: AbortSignal) {
    return request<CommunityPublication & { document: Template }>(
      publications + '/' + encodeURIComponent(id), { signal }
    )
  },
  copy(sourceTemplateId: string, name: string, key: string) {
    return request<Pick<TemplateDraft, 'id' | 'version' | 'status' | 'sourceTemplateId' | 'document'>>(
      '/api/v2/template-drafts', {
        method: 'POST',
        headers: { 'Idempotency-Key': key },
        body: JSON.stringify({ sourceTemplateId, name })
      }
    )
  }
}
