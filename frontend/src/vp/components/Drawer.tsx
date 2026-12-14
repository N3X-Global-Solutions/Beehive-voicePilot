import { DialogShell, type ModalProps } from './Modal'

export type DrawerProps = ModalProps

/** Side panel from the right. On phone it opens full screen with Back at the top (183). */
export function Drawer(props: DrawerProps) {
  return <DialogShell {...props} variant="drawer" />
}
