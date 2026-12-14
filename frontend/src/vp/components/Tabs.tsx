import { useId, useRef, type KeyboardEvent, type ReactNode } from 'react'
import s from './Tabs.module.css'
import { cx } from './cx'

export interface TabItem<V extends string = string> {
  value: V
  label: ReactNode
  /** Optional count pill ("3"). */
  count?: number | string
}

export interface TabRenderProps {
  role: 'tab'
  id: string
  className: string
  'aria-selected': boolean
  'aria-controls'?: string
  tabIndex: number
  onKeyDown: (e: KeyboardEvent<HTMLElement>) => void
  onClick: () => void
  children: ReactNode
}

export interface TabsProps<V extends string = string> {
  items: readonly TabItem<V>[]
  value: V
  onChange: (value: V) => void
  /** aria-label of the tablist, e.g. "Settings sections". */
  label: string
  /**
   * Render each tab yourself (e.g. a router <Link> for route-based tabs like Settings).
   * Spread the given props onto the element. Default: a <button>.
   */
  renderTab?: (item: TabItem<V>, props: TabRenderProps) => ReactNode
  /** Panel content for the selected tab. Omit for route-based tabs that render their own page. */
  children?: ReactNode
  className?: string
}

/** Underlined tabs (Settings: `.s-tabs`). Arrow keys / Home / End move between tabs. */
export function Tabs<V extends string>({ items, value, onChange, label, renderTab, children, className }: TabsProps<V>) {
  const base = useId()
  const listRef = useRef<HTMLDivElement>(null)
  const tabId = (v: string) => `${base}-tab-${v}`
  const panelId = `${base}-panel`

  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    const i = items.findIndex((t) => t.value === value)
    let next = -1
    if (e.key === 'ArrowRight') next = (i + 1) % items.length
    else if (e.key === 'ArrowLeft') next = (i - 1 + items.length) % items.length
    else if (e.key === 'Home') next = 0
    else if (e.key === 'End') next = items.length - 1
    if (next < 0) return
    e.preventDefault()
    onChange(items[next].value)
    requestAnimationFrame(() => {
      listRef.current?.querySelector<HTMLElement>(`[id="${tabId(items[next].value)}"]`)?.focus()
    })
  }

  return (
    <div className={className}>
      <div ref={listRef} role="tablist" aria-label={label} className={s.list}>
        {items.map((item) => {
          const selected = item.value === value
          const content = (
            <>
              {item.label}
              {item.count != null && <span className={s.count}>{item.count}</span>}
            </>
          )
          const props: TabRenderProps = {
            role: 'tab',
            id: tabId(item.value),
            className: s.tab,
            'aria-selected': selected,
            'aria-controls': children != null ? panelId : undefined,
            tabIndex: selected ? 0 : -1,
            onKeyDown,
            onClick: () => onChange(item.value),
            children: content,
          }
          if (renderTab) return <span key={item.value} style={{ display: 'contents' }}>{renderTab(item, props)}</span>
          return <button key={item.value} type="button" {...props} />
        })}
      </div>
      {children != null && (
        <div role="tabpanel" id={panelId} aria-labelledby={tabId(value)} tabIndex={0} className={cx(s.panel)}>
          {children}
        </div>
      )}
    </div>
  )
}
