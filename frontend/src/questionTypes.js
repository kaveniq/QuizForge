export const BLANK_PLACEHOLDER = '____'
export const BLANK_PATTERN = /_{3,}[^\S\r\n]*\d+[^\S\r\n]*_{3,}|_{3,}/g

export const QUESTION_TYPE = Object.freeze({
  SINGLE: 'single',
  MULTIPLE: 'multiple',
  JUDGE: 'judge',
  FILL_BLANK: 'fill_blank',
  TERM_DEFINITION: 'term_definition',
  SHORT_ANSWER: 'short_answer',
})

export const QUESTION_TYPES = Object.freeze({
  [QUESTION_TYPE.SINGLE]: { label: '单选', usesOptions: true },
  [QUESTION_TYPE.MULTIPLE]: { label: '多选', usesOptions: true },
  [QUESTION_TYPE.JUDGE]: { label: '判断' },
  [QUESTION_TYPE.FILL_BLANK]: { label: '填空', fill: true },
  [QUESTION_TYPE.TERM_DEFINITION]: { label: '名词解释', subjective: true },
  [QUESTION_TYPE.SHORT_ANSWER]: { label: '简答', subjective: true },
})

export function splitBlanks(stem) {
  if (typeof stem !== 'string' || !stem) return ['']
  return stem.split(BLANK_PATTERN)
}

export function countBlanks(stem) {
  if (typeof stem !== 'string' || !stem) return 0
  return stem.match(BLANK_PATTERN)?.length ?? 0
}

export function normalizeBlankPlaceholders(stem) {
  if (typeof stem !== 'string') return ''
  return stem.replace(BLANK_PATTERN, BLANK_PLACEHOLDER)
}

export function appendBlankPlaceholder(stem) {
  const text = typeof stem === 'string' ? stem : ''
  if (!text) return BLANK_PLACEHOLDER
  return text.endsWith('_') ? `${text} ${BLANK_PLACEHOLDER}` : `${text}${BLANK_PLACEHOLDER}`
}

export function removeBlankAt(stem, targetIndex) {
  if (typeof stem !== 'string' || targetIndex < 0) return typeof stem === 'string' ? stem : ''
  let current = 0
  return stem.replace(BLANK_PATTERN, (match) => {
    const matched = current === targetIndex
    current += 1
    return matched ? '' : match
  })
}

export function emptyAnswer(question) {
  return QUESTION_TYPES[question.type]?.fill
    ? Array.from({ length: countBlanks(question.stem) }, () => '')
    : ''
}

export function formatAnswer(answer) {
  if (!Array.isArray(answer)) return answer
  return answer.map((item) => Array.isArray(item) ? item.join(' / ') : item).join('；')
}
