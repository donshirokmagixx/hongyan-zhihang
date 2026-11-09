import { useState } from 'react'
import { DialogSurface } from './DialogSurface'

interface ImageLightboxProps {
  open: boolean
  onClose: () => void
  src: string
  alt: string
  caption?: string
}

export function ImageLightbox({ open, onClose, src, alt, caption }: ImageLightboxProps) {
  const [failedSrc, setFailedSrc] = useState('')
  const [openedImage, setOpenedImage] = useState(open ? { src, alt, caption } : null)
  // Keep only a source that has actually been opened, including the short exit period.
  // A closed, never-opened lightbox must not fetch an additional no-store artifact.
  if (open && (openedImage?.src !== src || openedImage.alt !== alt || openedImage.caption !== caption)) {
    setOpenedImage({ src, alt, caption })
  }
  const image = open ? { src, alt, caption } : openedImage
  return <DialogSurface open={open} onClose={onClose} title="原始观测" variant="lightbox">
    {image && <figure className="ui-lightbox">
      {failedSrc === image.src ? <div className="ui-lightbox__missing" role="status"><strong>原图暂不可读取</strong><p>请检查工件与运行时服务。保留原始引用，不替换其他图像。</p><button type="button" className="ui-lightbox__retry" onClick={() => setFailedSrc('')}>重新读取</button></div> :
        <img key={image.src} src={image.src} alt={image.alt} decoding="async" onError={() => setFailedSrc(image.src)} />}
      {image.caption && <figcaption>{image.caption}</figcaption>}
    </figure>}
  </DialogSurface>
}
