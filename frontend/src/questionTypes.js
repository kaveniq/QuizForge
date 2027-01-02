export const BLANK_PLACEHOLDER = '____'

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

export function emptyAnswer(question) {
  return QUESTION_TYPES[question.type]?.fill
    ? question.stem.split(BLANK_PLACEHOLDER).slice(1).map(() => '')
    : ''
}

export function formatAnswer(answer) {
  if (!Array.isArray(answer)) return answer
  return answer.map((item) => Array.isArray(item) ? item.join(' / ') : item).join('；')
}
