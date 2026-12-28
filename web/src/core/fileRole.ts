// What a file of an asset is for, in words (the role itself is part of the manifest).
import { tr } from './i18n'

const ROLES: Record<string, string> = {
  primary: tr('main'), preview: tr('preview'), source: tr('source'), texture: tr('texture'), report: tr('report'), part: tr('part'),
}
export const fileRole = (role: string) => ROLES[role] ?? role
