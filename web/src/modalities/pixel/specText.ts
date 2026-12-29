// Rules of a pixel spec in words (the values themselves are part of the file format).
import { tr } from '@/core/i18n'

const RULES: Record<string, string> = {
  required: tr('required'), optional: tr('optional'), none: tr('none'), binary: tr('on or off'), allow: tr('free'), translucent: tr('translucent'),
  bottom: tr('at the bottom'), top: tr('at the top'), center: tr('at the center'), floor: tr('on the floor'),
}
export const ruleText = (value: string) => RULES[value] ?? value
