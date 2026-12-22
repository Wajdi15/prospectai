import { useEffect, useState } from "react";
import { formatDate } from "@/components/research";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Badge, Input, Label, Select } from "@/components/ui/form";
import {
  api,
  type ResumeEngine,
  type ResumeSettings,
  type ResumeTemplateCheck,
  type ResumeTemplateInfo,
} from "@/lib/api";

const BLOCKS = ["summary", "experience", "projects", "skills", "education"];
const LANGUAGES = ["en", "fr", "de"];
const ENGINES: ResumeEngine[] = ["pdflatex", "xelatex", "lualatex"];
type Message = { kind: "info" | "error"; text: string };

export function ResumeSettingsCard() {
  const [template, setTemplate] = useState<ResumeTemplateInfo | null>(null);
  const [check, setCheck] = useState<ResumeTemplateCheck | null>(null);
  const [snippet, setSnippet] = useState("");
  const [settings, setSettings] = useState<ResumeSettings | null>(null);
  const [message, setMessage] = useState<Message | null>(null);

  const fail = (e: unknown) => setMessage({ kind: "error", text: (e as Error).message });

  useEffect(() => {
    api.resumeSettings().then(setSettings).catch(fail);
    api.resumeTemplate().then(setTemplate).catch(fail);
    api.resumeSnippet().then((r) => setSnippet(r.snippet)).catch(() => setSnippet(""));
  }, []);

  const upload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    try {
      const result = await api.uploadResumeTemplate(Array.from(files));
      setTemplate(result.template);
      setCheck(result.check);
      setMessage({ kind: "info", text: "Template uploaded." });
    } catch (e) {
      fail(e);
    }
  };

  const runCheck = async () => {
    try {
      setCheck(await api.checkResumeTemplate());
    } catch (e) {
      fail(e);
    }
  };

  const remove = async () => {
    if (!window.confirm("Delete the stored template?")) return;
    try {
      await api.deleteResumeTemplate();
      setTemplate(null);
      setCheck(null);
    } catch (e) {
      fail(e);
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(snippet);
      setMessage({ kind: "info", text: "Copied." });
    } catch {
      setMessage({ kind: "error", text: "Copying failed. Select the text and copy it." });
    }
  };

  const save = async () => {
    if (!settings) return;
    try {
      const { engine_found: _found, ...input } = settings;
      const saved = await api.saveResumeSettings({
        ...input,
        engine_path: settings.engine_path?.trim() || null,
      });
      setSettings(saved);
      setMessage({ kind: "info", text: "Saved." });
    } catch (e) {
      fail(e);
    }
  };

  const setTitle = (language: string, block: string, value: string) =>
    setSettings((s) =>
      s && {
        ...s,
        section_titles: {
          ...s.section_titles,
          [language]: { ...s.section_titles[language], [block]: value },
        },
      },
    );

  return (
    <Card id="resume">
      <CardHeader>
        <CardTitle>Résumé</CardTitle>
        <CardDescription>
          Your own LaTeX template, the engine that builds it, and the section titles used for
          each language. Template files are only read, never run by ProspectAI.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6 text-sm">
        {message && <Alert variant={message.kind}>{message.text}</Alert>}

        <div className="space-y-2">
          <Label htmlFor="resume-template-files">
            Template files (one .tex, plus optional .cls, .sty, .png, .jpg)
          </Label>
          <Input
            id="resume-template-files"
            type="file"
            multiple
            accept=".tex,.cls,.sty,.png,.jpg,.jpeg"
            onChange={(e) => {
              upload(e.target.files);
              e.target.value = "";
            }}
          />
          {template ? (
            <p>
              Stored: <span className="font-mono text-xs">{template.files.join(", ")}</span>
              <span className="text-muted-foreground">
                {" "}
                · uploaded {formatDate(template.uploaded_at)}
              </span>
            </p>
          ) : (
            <p className="text-muted-foreground">No template uploaded.</p>
          )}
          <div className="flex gap-2">
            <Button size="sm" variant="outline" onClick={runCheck}>
              Check
            </Button>
            <Button size="sm" variant="ghost" disabled={!template} onClick={remove}>
              Delete template
            </Button>
          </div>
          {check && (
            <div className="space-y-1">
              <p>
                <Badge variant={check.ok ? "default" : "warning"}>
                  {check.ok ? "Template is ready" : "Needs changes"}
                </Badge>
                {check.blocks.length > 0 && (
                  <span className="text-muted-foreground"> Blocks found: {check.blocks.join(", ")}</span>
                )}
              </p>
              {check.problems.length > 0 && (
                <ul className="list-disc space-y-1 pl-5">
                  {check.problems.map((p, i) => (
                    <li key={i}>{p.line ? `Line ${p.line}: ${p.message}` : p.message}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>

        <div className="space-y-2 border-t pt-4">
          <p className="font-medium">Starter commands</p>
          <p className="text-muted-foreground">
            Mark each block with <code>% prospectai:begin summary</code> and{" "}
            <code>% prospectai:end summary</code> (also experience, projects, skills, education)
            and define these commands in your template.
          </p>
          <pre className="overflow-x-auto rounded-md border bg-muted p-3 text-xs">{snippet}</pre>
          <Button size="sm" variant="outline" disabled={!snippet} onClick={copy}>
            Copy
          </Button>
        </div>

        {settings && (
          <div className="space-y-4 border-t pt-4">
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="space-y-1">
                <Label htmlFor="resume-engine">Engine</Label>
                <Select
                  id="resume-engine"
                  value={settings.engine}
                  onChange={(e) => setSettings({ ...settings, engine: e.target.value as ResumeEngine })}
                >
                  {ENGINES.map((engine) => (
                    <option key={engine} value={engine}>
                      {engine}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1 sm:col-span-2">
                <Label htmlFor="resume-engine-path">Engine path (optional)</Label>
                <Input
                  id="resume-engine-path"
                  placeholder="Absolute path, if the engine is not on your PATH"
                  value={settings.engine_path ?? ""}
                  onChange={(e) => setSettings({ ...settings, engine_path: e.target.value })}
                />
              </div>
            </div>
            <p>
              {settings.engine_found ? (
                <Badge variant="default">Engine found</Badge>
              ) : (
                <span className="text-muted-foreground">
                  No engine found — you can still download the .tex files.
                </span>
              )}
            </p>
            <div className="space-y-1">
              <Label htmlFor="resume-page-limit">Page limit</Label>
              <Select
                id="resume-page-limit"
                className="w-28"
                value={settings.page_limit}
                onChange={(e) => setSettings({ ...settings, page_limit: Number(e.target.value) })}
              >
                {[1, 2, 3].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </Select>
            </div>
            <table className="w-full text-left">
              <caption className="pb-1 text-left font-medium">Section titles</caption>
              <thead>
                <tr>
                  <th scope="col" className="pr-2">
                    Block
                  </th>
                  {LANGUAGES.map((language) => (
                    <th key={language} scope="col" className="pr-2 uppercase">
                      {language}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {BLOCKS.map((block) => (
                  <tr key={block}>
                    <th scope="row" className="pr-2 font-normal capitalize">
                      {block}
                    </th>
                    {LANGUAGES.map((language) => (
                      <td key={language} className="pr-2 pb-1">
                        <Input
                          aria-label={`${block} title (${language})`}
                          maxLength={80}
                          value={settings.section_titles[language]?.[block] ?? ""}
                          onChange={(e) => setTitle(language, block, e.target.value)}
                        />
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            <Button onClick={save}>Save</Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
