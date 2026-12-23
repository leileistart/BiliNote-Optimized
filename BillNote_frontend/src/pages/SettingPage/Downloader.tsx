import { Outlet } from 'react-router-dom'
import Options from '@/components/Form/DownloaderForm/Options.tsx'
import ProxyConfig from '@/components/Form/DownloaderForm/ProxyConfig.tsx'
const Downloader = () => {
  return (
    <div className="sub-split">
      <div className="sub-side flex flex-col gap-3">
        <ProxyConfig />
        <Options></Options>
      </div>
      <div className="sub-main">
        <Outlet />
      </div>
    </div>
  )
}
export default Downloader
