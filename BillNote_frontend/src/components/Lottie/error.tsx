import { FC } from 'react'
import Lottie from 'lottie-react'
import error from '@/assets/Lottie/Error.json'

const Error: FC = () => {
  return (
    // 小屏上 450×450 会把失败卡挤出视野，这里按容器宽度自适应缩放
    <div className="flex aspect-square w-[180px] items-center justify-center sm:w-[280px]">
      <Lottie
        animationData={error}
        loop
        autoplay
        style={{
          width: '100%',
          height: '100%',
        }}
      />
    </div>
  )
}

export default Error
