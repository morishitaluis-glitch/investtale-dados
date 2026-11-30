# Como colocar a atualização diária de insiders no GitHub (grátis)

O GitHub vai rodar o `insiders.py` todo dia às 7h (Brasília), baixar os dados da CVM e salvar o
resultado em `dados/insiders.json`. O site lê esse arquivo direto do GitHub. Não precisa de senha
de FTP nem do seu computador ligado.

## 1. Criar a conta e o repositório
1. Crie uma conta grátis em https://github.com/signup.
2. Clique em **New repository** (botão verde, ou o **+** no canto superior direito).
3. **Repository name:** `investtale-dados`
4. Marque **Public** (precisa ser público para o site conseguir ler o arquivo; os dados já são públicos da CVM).
5. Marque **Add a README file** e clique em **Create repository**.

## 2. Enviar os arquivos
1. No repositório, clique em **Add file → Upload files**.
2. Arraste o arquivo **insiders.py** e a pasta **dados** (desta pasta `automacao\insiders`). Clique em **Commit changes**.
3. Agora o arquivo da automação: clique em **Add file → Create new file**.
4. No nome do arquivo, digite exatamente: `.github/workflows/insiders.yml`
5. Abra o arquivo `automacao\insiders\.github\workflows\insiders.yml` no seu computador, copie todo o conteúdo e cole no GitHub. Clique em **Commit changes**.

## 3. Dar permissão para a automação salvar o resultado
1. No repositório: **Settings → Actions → General**.
2. Em **Workflow permissions**, marque **Read and write permissions** e clique em **Save**.

## 4. Rodar a primeira vez
1. Aba **Actions** → clique em **Atualizar movimentações de insiders** → **Run workflow** → **Run workflow**.
2. Em 1 a 2 minutos deve aparecer um ✅ verde. Daí em diante roda sozinho todo dia.

## 5. Ligar o site
Me mande o seu **nome de usuário do GitHub**. Eu coloco no site o endereço
`https://raw.githubusercontent.com/SEU-USUARIO/investtale-dados/main/dados/insiders.json`
e gero um ZIP novo. Até lá, o site mostra uma cópia dos dados gerada no seu computador.
