import { createContext, useContext, useId, type ComponentPropsWithRef, type ReactNode } from 'react'
import { ErrorBlock } from './ErrorBlock'
import s from './Field.module.css'
import { cx } from './cx'

interface FieldCtx {
  id: string
  describedBy?: string
  invalid: boolean
  required?: boolean
}

const FieldContext = createContext<FieldCtx | null>(null)

export interface FieldProps {
  label: ReactNode
  /** Help line under the label input (e.g. "2–60 characters. Shown to your team and in call notes."). */
  help?: ReactNode
  /** Validation message from the frames; turns the control red and links it with aria-describedby (180). */
  error?: string
  /** Defaults to a generated id. */
  id?: string
  required?: boolean
  children: ReactNode
  className?: string
}

/**
 * Label + control + help + error. The control inside (TextInput/Select/TextArea)
 * picks up id, aria-describedby and aria-invalid from context.
 */
export function Field({ label, help, error, id, required, children, className }: FieldProps) {
  const auto = useId()
  const fieldId = id ?? `f${auto}`
  const helpId = help ? `${fieldId}-help` : undefined
  const errId = error ? `${fieldId}-err` : undefined
  const describedBy = [errId, helpId].filter(Boolean).join(' ') || undefined
  return (
    <FieldContext.Provider value={{ id: fieldId, describedBy, invalid: !!error, required }}>
      <div className={cx(s.field, className)}>
        <label className={s.label} htmlFor={fieldId}>
          {label}
        </label>
        {children}
        {error && <ErrorBlock variant="field" id={errId!} message={error} />}
        {help && (
          <p className={s.help} id={helpId}>
            {help}
          </p>
        )}
      </div>
    </FieldContext.Provider>
  )
}

function useFieldProps(props: { id?: string; 'aria-describedby'?: string; 'aria-invalid'?: unknown; required?: boolean }) {
  const ctx = useContext(FieldContext)
  return {
    id: props.id ?? ctx?.id,
    'aria-describedby': props['aria-describedby'] ?? ctx?.describedBy,
    'aria-invalid': (props['aria-invalid'] as boolean | undefined) ?? (ctx?.invalid ? true : undefined),
    required: props.required ?? ctx?.required,
  }
}

export type TextInputProps = ComponentPropsWithRef<'input'>

export function TextInput({ className, ...props }: TextInputProps) {
  const a11y = useFieldProps(props)
  return <input {...props} {...a11y} className={cx(s.input, className)} />
}

export type TextAreaProps = ComponentPropsWithRef<'textarea'>

export function TextArea({ className, ...props }: TextAreaProps) {
  const a11y = useFieldProps(props)
  return <textarea {...props} {...a11y} className={cx(s.textarea, className)} />
}

export interface SelectOption {
  value: string
  label: string
  disabled?: boolean
}

export interface SelectProps extends ComponentPropsWithRef<'select'> {
  /** Either pass options or <option> children. */
  options?: readonly SelectOption[]
}

export function Select({ className, options, children, ...props }: SelectProps) {
  const a11y = useFieldProps(props)
  return (
    <select {...props} {...a11y} className={cx(s.select, className)}>
      {options
        ? options.map((o) => (
            <option key={o.value} value={o.value} disabled={o.disabled}>
              {o.label}
            </option>
          ))
        : children}
    </select>
  )
}
