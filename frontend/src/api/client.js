const API_V1 = '/api/v1'

/**
 * @typedef {Object} ApiErrorShape
 * @property {string} code
 * @property {string} message
 * @property {unknown} [detail]
 */

export class ApiError extends Error {
  /**
   * @param {string} code
   * @param {string} message
   * @param {unknown} [detail]
   * @param {number} [status]
   */
  constructor(code, message, detail = null, status = 0) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.message = message
    this.detail = detail
    this.status = status
  }
}

/**
 * @param {Response} response
 * @returns {Promise<unknown>}
 */
async function parseJsonBody(response) {
  const text = await response.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    throw new ApiError(
      'PARSE_ERROR',
      '服务器返回了无法解析的数据',
      text.slice(0, 200),
      response.status,
    )
  }
}

/**
 * @param {unknown} body
 * @param {number} status
 */
function throwFromErrorBody(body, status) {
  if (body && typeof body === 'object' && 'error' in body && body.error) {
    const err = /** @type {ApiErrorShape} */ (body.error)
    throw new ApiError(
      err.code || 'UNKNOWN',
      err.message || '请求失败',
      err.detail ?? null,
      status,
    )
  }
  throw new ApiError(
    'HTTP_ERROR',
    `请求失败（HTTP ${status}）`,
    body,
    status,
  )
}

/**
 * @param {string} path
 * @param {RequestInit} [options]
 * @returns {Promise<unknown>}
 */
async function request(path, options = {}) {
  let response
  try {
    response = await fetch(path, {
      ...options,
      headers: {
        Accept: 'application/json',
        ...(options.body !== undefined && !(options.body instanceof FormData)
          ? { 'Content-Type': 'application/json' }
          : {}),
        ...options.headers,
      },
    })
  } catch (error) {
    if (error && typeof error === 'object' && 'name' in error && error.name === 'AbortError') {
      throw error
    }
    throw new ApiError(
      'NETWORK_ERROR',
      '网络连接失败，请确认后端服务已启动',
      null,
      0,
    )
  }

  const body = await parseJsonBody(response)
  if (!response.ok) {
    throwFromErrorBody(body, response.status)
  }
  return body
}

/**
 * @param {Record<string, string | number | undefined | null>} [params]
 * @returns {string}
 */
function toQuery(params) {
  if (!params) return ''
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      sp.set(key, String(value))
    }
  }
  const q = sp.toString()
  return q ? `?${q}` : ''
}

/** @returns {Promise<{ status: string, version: string, db: string }>} */
export function getHealth() {
  return /** @type {Promise<{ status: string, version: string, db: string }>} */ (
    request('/health')
  )
}

/** @param {{ skip?: number, limit?: number }} [params] */
export function listBanks(params) {
  return request(`${API_V1}/banks${toQuery(params)}`)
}

/** @param {string} name */
export function createBank(name) {
  return request(`${API_V1}/banks`, {
    method: 'POST',
    body: JSON.stringify({ name }),
  })
}

/** @param {number} bankId @param {string} name */
export function renameBank(bankId, name) {
  return request(`${API_V1}/banks/${bankId}`, {
    method: 'PATCH',
    body: JSON.stringify({ name }),
  })
}

/** @param {number} bankId */
export function deleteBank(bankId) {
  return request(`${API_V1}/banks/${bankId}`, { method: 'DELETE' })
}

/** @param {number} bankId @param {File} file */
export function uploadDocument(bankId, file) {
  const form = new FormData()
  form.append('bank_id', String(bankId))
  form.append('file', file)
  return request(`${API_V1}/documents`, {
    method: 'POST',
    body: form,
  })
}

/** @param {number} bankId @param {{ skip?: number, limit?: number }} [params] */
export function listDocuments(bankId, params) {
  return request(`${API_V1}/banks/${bankId}/documents${toQuery(params)}`)
}

/** @param {number} documentId */
export function getDocumentImportStatus(documentId) {
  return request(`${API_V1}/documents/${documentId}/import-status`)
}

/** @param {number} documentId @param {RequestInit} [options] */
export function getDocumentCanonicalText(documentId, options = {}) {
  return request(`${API_V1}/documents/${documentId}/canonical-text`, options)
}

/** @param {number} documentId @param {'md' | 'txt'} [format] */
export function getDocumentCanonicalTextDownloadUrl(documentId, format = 'md') {
  return `${API_V1}/documents/${documentId}/canonical-text${toQuery({ download: 'true', format })}`
}

/** @param {number} documentId @param {'md' | 'txt'} [format] */
export async function downloadDocumentCanonicalText(documentId, format = 'md') {
  const url = getDocumentCanonicalTextDownloadUrl(documentId, format)
  let response
  try {
    response = await fetch(url, { method: 'GET' })
  } catch {
    throw new ApiError('NETWORK_ERROR', '网络连接失败，请确认后端服务已启动', null, 0)
  }
  if (!response.ok) {
    const body = await parseJsonBody(response)
    throwFromErrorBody(body, response.status)
  }
  const blob = await response.blob()
  const disposition = response.headers.get('content-disposition') || ''
  let filename = `document_${documentId}.${format}`
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i)
  if (utf8Match) {
    try {
      filename = decodeURIComponent(utf8Match[1].trim())
    } catch {
      filename = utf8Match[1].trim()
    }
  } else {
    const asciiMatch = disposition.match(/filename="([^"]+)"/i)
    if (asciiMatch) filename = asciiMatch[1]
  }
  const objectUrl = URL.createObjectURL(blob)
  try {
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
  } finally {
    URL.revokeObjectURL(objectUrl)
  }
}

/** @param {string} jobId */
export function getImportJob(jobId) {
  return request(`${API_V1}/import-jobs/${jobId}`)
}

/**
 * @param {{ bank_id?: number, document_id?: number, question_type?: string, extraction_source?: string, keyword?: string, wrong_only?: boolean, offset?: number, limit?: number }} [params]
 */
export function listQuestionAssets(params) {
  return request(`${API_V1}/assets/questions${toQuery(params)}`)
}

export function listExtractionFailures(documentId, params) {
  return request(`${API_V1}/documents/${documentId}/extraction-failures${toQuery(params)}`)
}

export function recoverExtractionFailure(documentId, failureId, question) {
  return request(`${API_V1}/documents/${documentId}/extraction-failures/${failureId}/recover`, {
    method: 'POST',
    body: JSON.stringify(question),
  })
}

export function retryExtractionFailures(documentId, failureId = null) {
  const path = `${API_V1}/documents/${documentId}/extraction-failures`
  return request(failureId == null ? `${path}/retry` : `${path}/${failureId}/retry`, { method: 'POST' })
}

/** @param {number} documentId */
export function deleteDocument(documentId) {
  return request(`${API_V1}/documents/${documentId}`, { method: 'DELETE' })
}

/**
 * @param {{ bank_id?: number, document_id?: number, skip?: number, limit?: number }} [params]
 */
export function listQuestions(params) {
  return request(`${API_V1}/questions${toQuery(params)}`)
}

/** @param {number} questionId */
export function getQuestion(questionId) {
  return request(`${API_V1}/questions/${questionId}`)
}

/**
 * @param {number} questionId
 * @param {{ type?: string, stem?: string, options?: Array<{ key: string, text: string }>, answer?: string | string[][], analysis?: string, key_points?: string[] | null }} patch
 */
export function updateQuestion(questionId, patch) {
  return request(`${API_V1}/questions/${questionId}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  })
}

/** @param {number} questionId @param {string | string[]} userAnswer */
export function submitAnswer(questionId, userAnswer) {
  return request(`${API_V1}/answers`, {
    method: 'POST',
    body: JSON.stringify({ question_id: questionId, user_answer: userAnswer }),
  })
}

export function selfEvaluateAnswer(recordId, isCorrect) {
  return request(`${API_V1}/answers/${recordId}/self-eval`, {
    method: 'PATCH',
    body: JSON.stringify({ is_correct: isCorrect }),
  })
}

export function overrideAnswer(recordId, isCorrect) {
  return request(`${API_V1}/answers/${recordId}/override`, {
    method: 'PATCH',
    body: JSON.stringify(isCorrect == null ? { revert: true } : { is_correct: isCorrect }),
  })
}

/** @param {{ bank_id?: number, skip?: number, limit?: number }} [params] */
export function listWrongRecords(params) {
  return request(`${API_V1}/records/wrong${toQuery(params)}`)
}

/** @param {number} questionId @param {string} [note] */
export function createIssue(questionId, note = '') {
  return request(`${API_V1}/issues`, {
    method: 'POST',
    body: JSON.stringify({ question_id: questionId, note }),
  })
}

/** @param {{ skip?: number, limit?: number }} [params] */
export function listIssues(params) {
  return request(`${API_V1}/issues${toQuery(params)}`)
}

/** @param {number} issueId */
export function deleteIssue(issueId) {
  return request(`${API_V1}/issues/${issueId}`, { method: 'DELETE' })
}

/**
 * @param {unknown} err
 * @returns {string}
 */
export function formatApiErrorMessage(err) {
  if (err instanceof ApiError) {
    if (err.code === 'NETWORK_ERROR') {
      return err.message
    }
    if (err.detail && typeof err.detail === 'object') {
      return `${err.message}（${err.code}）`
    }
    return err.message || '请求失败'
  }
  return '发生未知错误，请稍后重试'
}
