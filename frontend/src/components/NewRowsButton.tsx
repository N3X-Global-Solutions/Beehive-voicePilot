import { Icon } from './Icon'

/** "3 new calls" above a live list, while the reader is scrolled down and new rows wait above
 *  (they would push the list down otherwise). Clicking scrolls to the top and shows them. */
export function NewRowsButton({ count, one, many, onShow }: { count: number; one: string; many: string; onShow: () => void }) {
  const label = `${count.toLocaleString()} new ${count === 1 ? one : many}`
  return (
    <div className="new-rows">
      <span className="sr-only" aria-live="polite">
        {count > 0 ? `${label} above` : ''}
      </span>
      {count > 0 && (
        <button
          className="new-rows-btn"
          onClick={() => {
            const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
            window.scrollTo({ top: 0, behavior: reduce ? 'auto' : 'smooth' })
            onShow()
          }}
        >
          <Icon name="arrowUp" size={14} /> {label}
        </button>
      )}
    </div>
  )
}
