import { useState, useRef, type ReactNode } from "react"
import { Check, Copy } from "lucide-react"
import Markdown from "react-markdown"
import remarkGfm from "remark-gfm"
import rehypeHighlight from "rehype-highlight"
function Block({ children }: { children?: ReactNode }) {
  const ref = useRef<HTMLPreElement>(null)
  const [copied, set] = useState(false)
  return (
    <div className="block">
      <button
        title="Copy code"
        onClick={async () => {
          await navigator.clipboard.writeText(ref.current?.innerText || "")
          set(true)
          setTimeout(() => set(false), 1600)
        }}
      >
        {copied ? <Check /> : <Copy />}
      </button>
      <pre ref={ref}>{children}</pre>
    </div>
  )
}
export default function Answer({ content }: { content: string }) {
  return (
    <Markdown
      remarkPlugins={[remarkGfm]}
      rehypePlugins={[rehypeHighlight]}
      components={{ pre: Block, img: ({ alt }) => <i>{alt}</i> }}
    >
      {content}
    </Markdown>
  )
}
