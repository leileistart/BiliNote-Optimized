import { Outlet } from 'react-router-dom'
import Options from '@/components/Form/DownloaderForm/Options.tsx'
import ProxyConfig from '@/components/Form/DownloaderForm/ProxyConfig.tsx'
const Downloader = () => {
  return (
    <div className={'flex h-full min-h-0 bg-background'}>
      <div className={'flex min-h-0 w-[210px] shrink-0 flex-col gap-3 overflow-y-auto border-r border-border p-2'}>
        <ProxyConfig />
        <Options></Options>
      </div>
      <div className={'min-h-0 min-w-0 flex-4/5 overflow-y-auto'}>
        <Outlet />
      </div>
    </div>
  )
}
export default Downloader
