{{/* Standard labels. Call with (dict "name" <name> "component" <component>). */}}
{{- define "knowledge-agent.labels" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/part-of: knowledge-tree
{{- with .component }}
app.kubernetes.io/component: {{ . }}
{{- end }}
{{- end -}}

{{/*
EgressPolicy for one agent. Call with (dict "root" $ "agent" <agent values>).
Explicit egress: an inferred policy alone does not reach actors.
*/}}
{{- define "knowledge-agent.egressPolicy" -}}
---
apiVersion: api.kagent.dev/v1alpha3
kind: EgressPolicy
metadata:
  name: {{ .agent.name }}
  namespace: {{ .root.Values.namespace }}
  labels:
    {{- include "knowledge-agent.labels" (dict "name" .agent.name) | nindent 4 }}
spec:
  destinations:
    {{- range .agent.egressOrigins }}
    - origin: {{ . }}
    {{- end }}
{{- end -}}

{{/* Agent that runs an AgentTemplate. Call with (dict "root" $ "agent" <agent values> "component" <c>). */}}
{{- define "knowledge-agent.agent" -}}
---
apiVersion: api.kagent.dev/v1alpha3
kind: Agent
metadata:
  name: {{ .agent.name }}
  namespace: {{ .root.Values.namespace }}
  labels:
    {{- include "knowledge-agent.labels" (dict "name" .agent.name "component" .component) | nindent 4 }}
spec:
  harnessRef:
    name: {{ .root.Values.agents.harness }}
  template:
    ref:
      name: {{ .agent.templateName }}
  egressPolicyRefs:
    - name: {{ .agent.name }}
{{- end -}}

{{/* doc2vec selector labels. Call with the component name. */}}
{{- define "knowledge-agent.doc2vecSelector" -}}
app.kubernetes.io/name: doc2vec
app.kubernetes.io/component: {{ . }}
{{- end -}}

{{/* Qdrant API key env var for doc2vec containers. */}}
{{- define "knowledge-agent.qdrantKeyEnv" -}}
{{- with .Values.doc2vec.qdrant.apiKeySecret }}
- name: QDRANT_API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ . }}
      key: {{ $.Values.doc2vec.qdrant.apiKeySecretKey }}
      optional: true
{{- end }}
{{- end -}}

{{/* Embedding env vars shared by the controller (sync jobs) and the MCP server. */}}
{{- define "knowledge-agent.embeddingEnv" -}}
{{- $e := .Values.doc2vec.embedding }}
- name: EMBEDDING_PROVIDER
  value: openai
- name: OPENAI_BASE_URL
  value: {{ $e.baseUrl | quote }}
- name: OPENAI_MODEL
  value: {{ $e.model | quote }}
- name: EMBEDDING_DIMENSION
  value: {{ $e.dimension | quote }}
{{- if $e.apiKeySecret }}
- name: OPENAI_API_KEY
  valueFrom:
    secretKeyRef:
      name: {{ $e.apiKeySecret }}
      key: {{ $e.apiKeySecretKey }}
{{- else }}
# agentgateway injects the real key; the client only requires a non-empty one.
- name: OPENAI_API_KEY
  value: gateway-managed
{{- end }}
{{- end -}}

{{/* Restricted pod and container security contexts for doc2vec workloads. */}}
{{- define "knowledge-agent.podSecurityContext" -}}
runAsNonRoot: true
seccompProfile:
  type: RuntimeDefault
{{- end -}}
{{- define "knowledge-agent.containerSecurityContext" -}}
allowPrivilegeEscalation: false
capabilities:
  drop:
    - ALL
{{- end -}}

{{/* video2vec selector labels. */}}
{{- define "knowledge-agent.video2vecSelector" -}}
app.kubernetes.io/name: video2vec
app.kubernetes.io/component: api
{{- end -}}

{{/* rss2kb selector labels (both CronJobs' pods). */}}
{{- define "knowledge-agent.rss2kbSelector" -}}
app.kubernetes.io/name: rss2kb
app.kubernetes.io/part-of: knowledge-tree
{{- end -}}
