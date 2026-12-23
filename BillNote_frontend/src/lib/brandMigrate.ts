/**
 * 品牌键迁移的副作用入口。
 *
 * 必须在 main.tsx 里第一个 import：ES 模块按 import 出现顺序求值，
 * 这样迁移早于 useTheme（它在模块加载时就应用已保存的主题）执行。
 */
import { migrateLegacyLocalStorage } from './brand'

migrateLegacyLocalStorage()
