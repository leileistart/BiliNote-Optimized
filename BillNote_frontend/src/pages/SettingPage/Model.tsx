import Provider from '@/components/Form/modelForm/Provider.tsx'
import { Outlet } from 'react-router-dom'

const Model = () => {
  return (
    <div className="sub-split">
      <div className="sub-side">
        <Provider></Provider>
      </div>
      <div className="sub-main">
        <Outlet />
      </div>
    </div>
  )
}
export default Model
