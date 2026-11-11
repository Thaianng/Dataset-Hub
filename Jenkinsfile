// Build the Dataset Hub images and push them to Harbor with the short commit sha as tag.
// ArgoCD Image Updater (gitops-config/image-updater/dataset-hub-h200.yaml) bumps the
// tags in gitops-config; ArgoCD then deploys helm-charts/dataset-hub to the h200 cluster.
pipeline {
  agent none
  environment {
    REGISTRY      = "harbor-core.harbor.svc.cluster.local:80"
    PROJECT       = "mlops"
    IMAGE_PREFIX  = "dataset-hub"
    GITEA_URL     = "http://gitea-http.gitea.svc.cluster.local:3000"
    GITEA_REPO    = "vts-ai/Dataset_Hub"
  }

  stages {
    stage('Build & Push Images (Kaniko)') {
      agent {
        kubernetes {
          // The UI webpack build is memory-heavy, so it gets its own Kaniko container and
          // runs in parallel with the three small images.
          yaml """
apiVersion: v1
kind: Pod
spec:
  containers:
  - name: kaniko
    image: gcr.io/kaniko-project/executor:debug
    command:
    - /busybox/cat
    tty: true
    resources:
      requests:
        cpu: "1"
        memory: 2Gi
      limits:
        memory: 6Gi
    volumeMounts:
    - name: workspace-volume
      mountPath: /home/jenkins/agent
  - name: kaniko-ui
    image: gcr.io/kaniko-project/executor:debug
    command:
    - /busybox/cat
    tty: true
    resources:
      requests:
        cpu: "2"
        memory: 6Gi
      limits:
        memory: 12Gi
    volumeMounts:
    - name: workspace-volume
      mountPath: /home/jenkins/agent
  volumes:
  - name: workspace-volume
    emptyDir: {}
"""
        }
      }

      steps {
        checkout scm
        script {
          env.TAG = sh(
            script: "git rev-parse --short HEAD",
            returnStdout: true
          ).trim()
          env.GIT_COMMIT_FULL = sh(
            script: "git rev-parse HEAD",
            returnStdout: true
          ).trim()
          echo "Building tag: ${env.TAG} | commit: ${env.GIT_COMMIT_FULL}"
        }

        // Notify pending — runs on jnlp container (curl available)
        withCredentials([string(credentialsId: 'gitea-token', variable: 'GITEA_TOKEN')]) {
          sh """
            curl -s -o /dev/null -X POST \
              "${GITEA_URL}/api/v1/repos/${GITEA_REPO}/statuses/${GIT_COMMIT_FULL}" \
              -H "Authorization: token \${GITEA_TOKEN}" \
              -H "Content-Type: application/json" \
              -d '{"state":"pending","context":"jenkins/build","description":"Building...","target_url":"'"${BUILD_URL}"'"}'
          """
        }

        script {
          // [image suffix, Kaniko context (relative to repo root), Dockerfile]
          // Contexts match cvat/hub-infra/compose.yml so local and CI builds stay identical.
          def backendImages = [
            ['server',  '.', 'cvat/hub-infra/Dockerfile.server'],
            ['grafana', '.', 'cvat/hub-infra/Dockerfile.grafana'],
            ['vector',  '.', 'cvat/hub-infra/Dockerfile.vector'],
          ]
          def uiImages = [
            ['ui', 'cvat', 'cvat/Dockerfile.ui'],
          ]
          parallel(
            backend: { kanikoBuild('kaniko', backendImages) },
            ui:      { kanikoBuild('kaniko-ui', uiImages) },
          )
        }

        // Notify success — still inside the agent pod, no need to wait for a new executor
        withCredentials([string(credentialsId: 'gitea-token', variable: 'GITEA_TOKEN')]) {
          sh """
            curl -s -o /dev/null -X POST \
              "${GITEA_URL}/api/v1/repos/${GITEA_REPO}/statuses/${GIT_COMMIT_FULL}" \
              -H "Authorization: token \${GITEA_TOKEN}" \
              -H "Content-Type: application/json" \
              -d '{"state":"success","context":"jenkins/build","description":"Build and push succeeded ✅","target_url":"'"${BUILD_URL}"'"}'
          """
        }

        echo "✅ Images pushed: ${env.REGISTRY}/${env.PROJECT}/${env.IMAGE_PREFIX}-{server,ui,grafana,vector}:${env.TAG}"
      }
    }
  }

  post {
    failure {
      // Failure still requires a node since the stage may abort before the pod is available
      node('built-in') {
        withCredentials([string(credentialsId: 'gitea-token', variable: 'GITEA_TOKEN')]) {
          sh """
            curl -s -o /dev/null -X POST \
              "${GITEA_URL}/api/v1/repos/${GITEA_REPO}/statuses/${GIT_COMMIT_FULL}" \
              -H "Authorization: token \${GITEA_TOKEN}" \
              -H "Content-Type: application/json" \
              -d '{"state":"failure","context":"jenkins/build","description":"Build failed ❌","target_url":"'"${BUILD_URL}"'"}'
          """
        }
      }
    }
  }
}

// Build images one after another in a single Kaniko container. --cleanup resets the
// container filesystem between builds so the next image starts from a clean root.
def kanikoBuild(String containerName, List images) {
  container(containerName) {
    withCredentials([usernamePassword(
      credentialsId: '550c638f-b875-4939-9f62-11f4b804c80f',
      usernameVariable: 'USERNAME',
      passwordVariable: 'PASSWORD'
    )]) {
      def registry = env.REGISTRY
      sh """
        mkdir -p /kaniko/.docker
        AUTH=\$(echo -n "\${USERNAME}:\${PASSWORD}" | base64 | tr -d '\\n')
        printf '{\\n  "auths": {\\n    "${registry}": {\\n      "auth": "%s"\\n    }\\n  }\\n}' "\$AUTH" > /kaniko/.docker/config.json
      """
      for (image in images) {
        def destination = "${env.REGISTRY}/${env.PROJECT}/${env.IMAGE_PREFIX}-${image[0]}:${env.TAG}"
        echo "=== Building ${destination}"
        sh """
          /kaniko/executor \\
            --dockerfile=${env.WORKSPACE}/${image[2]} \\
            --context=${env.WORKSPACE}/${image[1]} \\
            --destination=${destination} \\
            --compressed-caching=false \\
            --cleanup \\
            --insecure \\
            --insecure-registry ${registry} \\
            --skip-tls-verify \\
            --skip-tls-verify-pull
        """
      }
    }
  }
}
