import { applyAppearance } from '@/core/appearance'
import { initLanguage } from '@/core/i18n'
import './index.css'

applyAppearance()

// The language comes first: the app modules translate their tables when they are evaluated.
initLanguage().then(() => import('./boot'))
