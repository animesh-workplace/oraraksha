import { addCollection } from '@iconify/vue'
import solarSubset from '~/utils/solar-icons.json'

export default defineNuxtPlugin(() => {
  addCollection(solarSubset as Parameters<typeof addCollection>[0])
})
