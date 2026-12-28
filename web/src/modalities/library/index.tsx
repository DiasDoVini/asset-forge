// Asset library: free ready-made assets, packs downloaded by hand and the license register of the projects.
import { Library } from 'lucide-react'
import { AssetPicker } from '@/core/components/AssetPicker'
import { tr } from '@/core/i18n'
import { registerModality } from '@/core/registry'
import LibraryPage from './LibraryPage'

registerModality({
  name: 'library',
  title: tr('Asset library'),
  icon: Library,
  routes: [{ path: '/library', element: <LibraryPage /> }],
  fields: {
    material_asset: {
      placement: 'input',
      render: (ctx) => (
        <AssetPicker project={ctx.project} modality="2d" value={ctx.value as string | undefined} onChange={ctx.set} placeholder={tr('Choose the material')} />
      ),
    },
  },
})
