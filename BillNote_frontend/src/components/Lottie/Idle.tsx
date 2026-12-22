import { FC } from 'react'
import Lottie from 'lottie-react'
import loadingJson from '@/assets/Lottie/idle.json'

const Idle: FC = () => {
  return (
    // 小屏按容器缩放，别把「输入链接开始」的提示挤出首屏
    <div className="flex aspect-square w-[160px] items-center justify-center sm:w-[240px]">
      <Lottie
        animationData={loadingJson}
        loop
        autoplay
        style={{ width: '100%', height: '100%' }}
      />
    </div>
  )
}

export default Idle
