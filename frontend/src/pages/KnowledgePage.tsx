import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FolderGit2, Lock, Plus, Save, StickyNote, Trash2, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useBlocker } from 'react-router'
import { toast } from 'sonner'
import { AchievementList } from '../components/knowledge/AchievementList'
import { DescriptionField, EntryFields } from '../components/knowledge/EntryFields'
import { OrganizeDialog } from '../components/knowledge/OrganizeDialog'
import { ProfileEditor } from '../components/knowledge/ProfileEditor'
import { SkillsEditor } from '../components/knowledge/SkillsEditor'
import { Button } from '../components/ui/button'
import { ConfirmDialog } from '../components/ui/confirm'
import { Badge, EmptyState, ErrorState, Input, Panel, Skeleton } from '../components/ui/misc'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/tabs'
import { errorMessage } from '../hooks/useJobs'
import { api } from '../lib/api'
import { cleanFacts, draftProblems, newProject, slugify, uniqueId } from '../lib/knowledge'
import type { FactNote, FactProject, Facts, FactsState } from '../lib/types'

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
      {query.data && <Editor key={query.dataUpdatedAt} state={query.data} />}
    </div>
  )
}

function Editor({ state }: { state: FactsState }) {
  const client = useQueryClient()
  const [draft, setDraft] = useState<Facts>(state.facts)
  const dirty = JSON.stringify(draft) !== JSON.stringify(state.facts)
  const problems = draftProblems(draft)

  const save = useMutation({
    mutationFn: () => api.saveFacts(cleanFacts(draft)),
    onSuccess: (next) => {
      client.setQueryData(FACTS_KEY, next) // remounts the editor with the saved state
      toast.success('Saved. The next run uses these facts.')
    },
    onError: (e) => toast.error(errorMessage(e)),
  })

  useEffect(() => {
    if (!dirty) return
    const onUnload = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', onUnload)
    return () => window.removeEventListener('beforeunload', onUnload)
  }, [dirty])
  const blocker = useBlocker(dirty && !save.isPending)

  const set = <K extends keyof Facts>(key: K, value: Facts[K]) =>
    setDraft((d) => ({ ...d, [key]: value }))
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
          <Badge tone="warn">Not used yet: cv/projects/{state.uncovered.join(', ')}</Badge>
        )}
        {problems.length > 0 && <span className="text-xs text-rose-300">{problems[0]}</span>}
        {dirty && <Badge tone="cue">Unsaved</Badge>}
        <Button
          variant="primary"
          size="sm"
          className="ml-auto"
          disabled={!dirty || problems.length > 0}
          loading={save.isPending}
          onClick={() => save.mutate()}
        >
          <Save aria-hidden /> Save changes
        </Button>
      </div>

      <Tabs defaultValue="projects">
        <TabsList>
          <TabsTrigger value="profile">Profile</TabsTrigger>
          <TabsTrigger value="skills">Skills</TabsTrigger>
          <TabsTrigger value="experience">Experience</TabsTrigger>
          <TabsTrigger value="projects">Projects</TabsTrigger>
          <TabsTrigger value="certifications">Certifications</TabsTrigger>
          <TabsTrigger value="hackathons">Hackathons</TabsTrigger>
          <TabsTrigger value="publications">Publications</TabsTrigger>
          <TabsTrigger value="notes">More about me</TabsTrigger>
        </TabsList>

        <TabsContent value="profile">
          <ProfileEditor
            person={draft.person}
            education={draft.education}
            onPerson={(person) => set('person', person)}
            onEducation={(education) => set('education', education)}
          />
        </TabsContent>

        <TabsContent value="skills">
          <SkillsEditor
            skills={draft.skills}
            cvLabels={state.cv_skill_labels}
            onChange={(skills) => set('skills', skills)}
          />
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
                label={`${exp.role}, ${exp.org}`}
                kind="experience"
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
            onAdd={(name) =>
              setDraft((d) => ({ ...d, projects: [...d.projects, newProject(name, d)] }))
            }
          />
          {draft.projects.length === 0 && (
            <EmptyState title="No projects yet">
              <span className="text-xs text-ink-500">
                Without projects, every CV leaves out its project section.
              </span>
            </EmptyState>
          )}
          {draft.projects.map((project, i) => (
            <ProjectCard
              key={project.id}
              project={project}
              onChange={(next) => setProject(i, next)}
              onRemove={() =>
                setDraft((d) => ({ ...d, projects: d.projects.filter((_, j) => j !== i) }))
              }
            />
          ))}
        </TabsContent>

        <TabsContent value="certifications">
          <AchievementList
            noun="certification"
            hint="Courses and certificates. They print on your CV as they are."
            items={draft.certifications ?? []}
            onChange={(items) => set('certifications', items)}
          />
        </TabsContent>

        <TabsContent value="hackathons">
          <AchievementList
            noun="hackathon"
            hint="Hackathons and competitions, with your result."
            items={draft.hackathons ?? []}
            onChange={(items) => set('hackathons', items)}
          />
        </TabsContent>

        <TabsContent value="publications">
          <AchievementList
            noun="publication"
            hint="Papers and preprints, with a link or DOI."
            items={draft.publications ?? []}
            withDoi
            onChange={(items) => set('publications', items)}
          />
        </TabsContent>

        <TabsContent value="notes">
          <Notes notes={draft.notes ?? []} onChange={(notes) => set('notes', notes)} />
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
        For each job the agent picks the 3 projects that match it best and fills your CV's project
        slots with them, best match first. Describe each project fully so it can choose well.
      </p>
    </Panel>
  )
}

function ProjectCard({
  project,
  onChange,
  onRemove,
}: {
  project: FactProject
  onChange: (next: FactProject) => void
  onRemove: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  return (
    <Panel className="p-5">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Input
          aria-label={`Name of ${project.name || 'project'}`}
          className="max-w-md font-medium"
          value={project.name}
          onChange={(e) => onChange({ ...project, name: e.target.value })}
        />
        <Button
          size="icon"
          variant="ghost"
          className="ml-auto"
          aria-label={`Remove ${project.name}`}
          onClick={() => setConfirming(true)}
        >
          <Trash2 aria-hidden />
        </Button>
      </div>
      <EntryFields label={project.name} kind="project" value={project} onChange={onChange} />
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Remove ${project.name}?`}
        description="Its facts are removed when you save, and later CVs can no longer use it."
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

function Notes({ notes, onChange }: { notes: FactNote[]; onChange: (next: FactNote[]) => void }) {
  const [organizing, setOrganizing] = useState<number | null>(null)
  const setNote = (i: number, patch: Partial<FactNote>) =>
    onChange(notes.map((x, j) => (j === i ? { ...x, ...patch } : x)))
  const current = organizing === null ? undefined : notes[organizing]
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
        <Panel key={note.id} className="space-y-3 p-4">
          <div className="flex items-center gap-2">
            <StickyNote className="size-4 text-accent" aria-hidden />
            <Input
              aria-label={`Note ${i + 1} title`}
              placeholder="Title, e.g. Courses"
              value={note.title}
              onChange={(e) => setNote(i, { title: e.target.value })}
            />
            <Button
              size="icon"
              variant="ghost"
              aria-label={`Remove note ${i + 1}`}
              onClick={() => onChange(notes.filter((_, j) => j !== i))}
            >
              <X aria-hidden />
            </Button>
          </div>
          <DescriptionField
            label={`Note ${i + 1}`}
            heading="Text"
            value={note.text}
            onChange={(text) => setNote(i, { text })}
            onOrganize={() => setOrganizing(i)}
          />
        </Panel>
      ))}
      <Button
        size="sm"
        onClick={() =>
          onChange([
            ...notes,
            {
              id: uniqueId(
                slugify('note'),
                notes.map((x) => x.id),
              ),
              title: '',
              text: '',
            },
          ])
        }
      >
        <Plus aria-hidden /> Add note
      </Button>
      <OrganizeDialog
        open={current !== undefined}
        onOpenChange={(open) => {
          if (!open) setOrganizing(null)
        }}
        text={current?.text ?? ''}
        kind="note"
        title={current?.title ?? ''}
        tools={[]}
        onApply={(text) => {
          if (organizing !== null) setNote(organizing, { text })
        }}
      />
    </div>
  )
}
