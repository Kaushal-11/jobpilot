import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BookOpen, Code2, FolderGit2, Lock, Plus, Save, StickyNote, Trash2, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useBlocker } from 'react-router'
import { toast } from 'sonner'
import { TagInput } from '../components/filters/TagInput'
import { EntryFields } from '../components/knowledge/EntryFields'
import { Button } from '../components/ui/button'
import { ConfirmDialog } from '../components/ui/confirm'
import {
  Badge,
  EmptyState,
  ErrorState,
  Input,
  Panel,
  Skeleton,
  Textarea,
} from '../components/ui/misc'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs'
import { errorMessage } from '../hooks/useJobs'
import { api } from '../lib/api'
import { cleanFacts, newProject, slugify, uniqueId } from '../lib/knowledge'
import type { FactProject, Facts, FactsState } from '../lib/types'

const FACTS_KEY = ['facts'] as const

export function KnowledgePage() {
  const query = useQuery({ queryKey: FACTS_KEY, queryFn: api.facts })
  return (
    <div className="relative space-y-6 pb-20">
      <div>
        <p className="legend !text-accent">Your profile</p>
        <h1 className="mt-1 font-display text-4xl font-bold tracking-tight text-ink-50">
          Knowledge
        </h1>
        <p className="mt-1 max-w-2xl text-sm text-ink-400">
          Everything the agent may say about you. Tailored CVs, letters and emails use only these
          facts (and your answers for a job), so the more complete they are, the better it can match
          a job. Saved changes apply to the next run.
        </p>
      </div>
      {query.isPending && <Skeleton className="h-96" />}
      {query.isError && (
        <ErrorState message={errorMessage(query.error)} onRetry={() => void query.refetch()} />
      )}
      {query.data && <Editor key={query.data.yaml} state={query.data} />}
    </div>
  )
}

function Editor({ state }: { state: FactsState }) {
  const client = useQueryClient()
  const [draft, setDraft] = useState<Facts>(state.facts)
  const [files, setFiles] = useState<Record<string, string>>(state.project_files)
  const [yamlText, setYamlText] = useState(state.yaml)

  const changedFiles = useMemo(
    () =>
      Object.fromEntries(Object.entries(files).filter(([n, t]) => state.project_files[n] !== t)),
    [files, state.project_files],
  )
  const formDirty =
    JSON.stringify(draft) !== JSON.stringify(state.facts) || Object.keys(changedFiles).length > 0
  const yamlDirty = yamlText !== state.yaml

  const saved = (next: FactsState) => {
    client.setQueryData(FACTS_KEY, next) // remounts the editor with the saved state
    toast.success('Saved. The next run uses these facts.')
  }
  const save = useMutation({
    mutationFn: () => api.saveFacts(cleanFacts(draft), changedFiles),
    onSuccess: saved,
    onError: (e) => toast.error(errorMessage(e)),
  })
  const saveYaml = useMutation({
    mutationFn: () => api.saveFactsYaml(yamlText),
    onSuccess: saved,
    onError: (e) => toast.error(errorMessage(e)),
  })

  useEffect(() => {
    if (!formDirty && !yamlDirty) return
    const onUnload = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', onUnload)
    return () => window.removeEventListener('beforeunload', onUnload)
  }, [formDirty, yamlDirty])
  const blocker = useBlocker((formDirty || yamlDirty) && !save.isPending && !saveYaml.isPending)

  const setProject = (i: number, next: FactProject) =>
    setDraft((d) => ({ ...d, projects: d.projects.map((p, j) => (j === i ? next : p)) }))

  return (
    <>
      <div className="sticky top-16 z-10 flex flex-wrap items-center gap-3 rounded-xl border border-ink-800 bg-ink-900/90 px-4 py-2.5 backdrop-blur">
        <span className="text-xs text-ink-400">
          Last updated {state.facts.updated} · {state.facts.projects.length} projects ·{' '}
          {state.facts.experience.length} roles
        </span>
        {state.uncovered.length > 0 && (
          <Badge tone="warn">No facts yet for {state.uncovered.join(', ')}</Badge>
        )}
        {formDirty && <Badge tone="cue">Unsaved</Badge>}
        <Button
          variant="primary"
          size="sm"
          className="ml-auto"
          disabled={!formDirty || yamlDirty}
          loading={save.isPending}
          onClick={() => save.mutate()}
        >
          <Save aria-hidden /> Save changes
        </Button>
      </div>

      <Tabs defaultValue="skills">
        <TabsList>
          <TabsTrigger value="skills">Skills</TabsTrigger>
          <TabsTrigger value="experience">Experience</TabsTrigger>
          <TabsTrigger value="projects">Projects</TabsTrigger>
          <TabsTrigger value="notes">More about me</TabsTrigger>
          <TabsTrigger value="yaml">Advanced (YAML)</TabsTrigger>
        </TabsList>

        <TabsContent value="skills">
          <Panel className="space-y-5 p-5">
            <p className="text-xs text-ink-500">
              The categories match the skill lines of your CV, so their names stay fixed. List
              everything you can honestly claim; each job's CV picks the relevant ones.
            </p>
            {Object.entries(draft.skills).map(([label, items]) => (
              <TagInput
                key={label}
                label={label}
                value={items}
                onChange={(next) =>
                  setDraft((d) => ({ ...d, skills: { ...d.skills, [label]: next } }))
                }
              />
            ))}
          </Panel>
        </TabsContent>

        <TabsContent value="experience" className="space-y-4">
          {draft.experience.map((exp, i) => (
            <Panel key={exp.id} className="p-5">
              <div className="mb-4">
                <h2 className="font-display text-base font-semibold text-ink-50">{exp.role}</h2>
                <p className="flex flex-wrap items-center gap-1.5 text-xs text-ink-400">
                  <Lock className="size-3" aria-hidden /> {exp.org} · {exp.dates} · {exp.location}
                </p>
              </div>
              <EntryFields
                label={exp.role}
                value={exp}
                onChange={(next) =>
                  setDraft((d) => ({
                    ...d,
                    experience: d.experience.map((e, j) => (j === i ? next : e)),
                  }))
                }
              />
            </Panel>
          ))}
        </TabsContent>

        <TabsContent value="projects" className="space-y-4">
          <AddProject
            onAdd={(name) => {
              const project = newProject(name, draft)
              setDraft((d) => ({ ...d, projects: [...d.projects, project] }))
              setFiles((f) => ({ ...f, [project.source_file!]: `# ${project.name}\n\n` }))
            }}
          />
          {draft.projects.map((project, i) => (
            <ProjectCard
              key={project.id}
              project={project}
              locked={state.locked.includes(project.name)}
              description={project.source_file ? files[project.source_file] : undefined}
              onChange={(next) => setProject(i, next)}
              onDescription={(text) =>
                project.source_file && setFiles((f) => ({ ...f, [project.source_file!]: text }))
              }
              onAddDescription={() => {
                const file = `${project.id}.md`
                setProject(i, { ...project, source_file: file })
                setFiles((f) => ({ ...f, [file]: f[file] ?? `# ${project.name}\n\n` }))
              }}
              onRemove={() =>
                setDraft((d) => ({ ...d, projects: d.projects.filter((_, j) => j !== i) }))
              }
            />
          ))}
        </TabsContent>

        <TabsContent value="notes">
          <Notes draft={draft} setDraft={setDraft} />
        </TabsContent>

        <TabsContent value="yaml">
          <Panel className="space-y-3 p-5">
            <p className="text-xs text-ink-500">
              The whole facts.yaml, for sections without a form (personal details, education,
              certifications, publications, hackathons). It is checked before saving, and the old
              file is kept as a backup in cv/facts.backups/.
            </p>
            {formDirty && (
              <p className="text-xs text-cue-300">
                Save or undo the form changes first; this editor shows the saved file.
              </p>
            )}
            <Textarea
              aria-label="facts.yaml"
              className="min-h-[60vh] font-mono text-xs"
              spellCheck={false}
              value={yamlText}
              onChange={(e) => setYamlText(e.target.value)}
            />
            <div className="flex justify-end gap-2">
              <Button
                size="sm"
                variant="ghost"
                disabled={!yamlDirty}
                onClick={() => setYamlText(state.yaml)}
              >
                Undo
              </Button>
              <Button
                size="sm"
                variant="primary"
                disabled={!yamlDirty || formDirty}
                loading={saveYaml.isPending}
                onClick={() => saveYaml.mutate()}
              >
                <Save aria-hidden /> Save YAML
              </Button>
            </div>
          </Panel>
        </TabsContent>
      </Tabs>

      <ConfirmDialog
        open={blocker.state === 'blocked'}
        onOpenChange={(open) => {
          if (!open && blocker.state === 'blocked') blocker.reset()
        }}
        title="Leave without saving?"
        description="Your changes to the facts are lost if you leave now."
        confirmLabel="Leave"
        danger
        onConfirm={() => blocker.proceed?.()}
      />
    </>
  )
}

function AddProject({ onAdd }: { onAdd: (name: string) => void }) {
  const [name, setName] = useState('')
  return (
    <Panel className="p-4">
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (!name.trim()) return
          onAdd(name)
          setName('')
        }}
      >
        <FolderGit2 className="size-4 text-accent" aria-hidden />
        <Input
          aria-label="New project name"
          placeholder="Name of a real project, e.g. Voice Search for Podcasts"
          className="min-w-64 flex-1"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button type="submit" size="sm" disabled={!name.trim()}>
          <Plus aria-hidden /> Add project
        </Button>
      </form>
      <p className="mt-2 text-xs text-ink-500">
        New projects can fill the job-specific project slot. Their description is saved in
        cv/projects/ and helps the agent pick the best one for each job.
      </p>
    </Panel>
  )
}

function ProjectCard({
  project,
  locked,
  description,
  onChange,
  onDescription,
  onAddDescription,
  onRemove,
}: {
  project: FactProject
  locked: boolean
  description: string | undefined
  onChange: (next: FactProject) => void
  onDescription: (text: string) => void
  onAddDescription: () => void
  onRemove: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  return (
    <Panel className="p-5">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {locked ? (
          <h2 className="font-display text-base font-semibold text-ink-50">{project.name}</h2>
        ) : (
          <Input
            aria-label={`Name of ${project.name}`}
            className="max-w-md font-medium"
            value={project.name}
            onChange={(e) => onChange({ ...project, name: e.target.value })}
          />
        )}
        {locked && (
          <Badge>
            <Lock className="size-3" aria-hidden /> on every CV
          </Badge>
        )}
        {!locked && (
          <Button
            size="icon"
            variant="ghost"
            className="ml-auto"
            aria-label={`Remove ${project.name}`}
            onClick={() => setConfirming(true)}
          >
            <Trash2 aria-hidden />
          </Button>
        )}
      </div>
      <EntryFields label={project.name} value={project} onChange={onChange} />
      {!locked && (
        <div className="mt-5">
          {description !== undefined ? (
            <label className="block">
              <span className="text-sm font-medium text-ink-100">Description</span>
              <span className="mt-0.5 block text-xs text-ink-500">
                Markdown, saved as cv/projects/{project.source_file}. What it is, how it works, the
                stack and results.
              </span>
              <Textarea
                aria-label={`${project.name} description`}
                className="mt-2 font-mono text-xs"
                rows={8}
                value={description}
                onChange={(e) => onDescription(e.target.value)}
              />
            </label>
          ) : (
            <Button size="sm" variant="ghost" onClick={onAddDescription}>
              <BookOpen aria-hidden /> Add a description file
            </Button>
          )}
        </div>
      )}
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Remove ${project.name}?`}
        description="Its facts are removed when you save. A description file moves to cv/facts.backups/."
        confirmLabel="Remove"
        danger
        onConfirm={() => {
          setConfirming(false)
          onRemove()
        }}
      />
    </Panel>
  )
}

function Notes({ draft, setDraft }: { draft: Facts; setDraft: (fn: (d: Facts) => Facts) => void }) {
  const notes = draft.notes ?? []
  const setNotes = (fn: (n: typeof notes) => typeof notes) =>
    setDraft((d) => ({ ...d, notes: fn(d.notes ?? []) }))
  return (
    <div className="space-y-4">
      <p className="text-xs text-ink-500">
        Courses, side work, tools you used, results, anything that fits nowhere else. Each note is a
        fact the agent may cite, so write only what is true.
      </p>
      {notes.length === 0 && (
        <EmptyState title="No notes yet">
          <span className="text-xs text-ink-500">Add one with the button below.</span>
        </EmptyState>
      )}
      {notes.map((note, i) => (
        <Panel key={note.id} className="space-y-2 p-4">
          <div className="flex items-center gap-2">
            <StickyNote className="size-4 text-accent" aria-hidden />
            <Input
              aria-label={`Note ${i + 1} title`}
              placeholder="Title, e.g. Courses"
              value={note.title}
              onChange={(e) =>
                setNotes((n) => n.map((x, j) => (j === i ? { ...x, title: e.target.value } : x)))
              }
            />
            <Button
              size="icon"
              variant="ghost"
              aria-label={`Remove note ${i + 1}`}
              onClick={() => setNotes((n) => n.filter((_, j) => j !== i))}
            >
              <X aria-hidden />
            </Button>
          </div>
          <Textarea
            aria-label={`Note ${i + 1} text`}
            rows={4}
            value={note.text}
            onChange={(e) =>
              setNotes((n) => n.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))
            }
          />
        </Panel>
      ))}
      <Button
        size="sm"
        onClick={() =>
          setNotes((n) => [
            ...n,
            {
              id: uniqueId(
                slugify('note'),
                n.map((x) => x.id),
              ),
              title: '',
              text: '',
            },
          ])
        }
      >
        <Plus aria-hidden /> Add note
      </Button>
      <p className="flex items-center gap-1.5 text-xs text-ink-600">
        <Code2 className="size-3" aria-hidden /> Notes are saved in facts.yaml under notes.
      </p>
    </div>
  )
}
