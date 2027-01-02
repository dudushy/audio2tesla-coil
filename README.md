# coil-prep

🇧🇷 Português · [🇬🇧 English](README.en.md)

App web (roda em Docker) que transforma uma música (link do YouTube ou do Spotify, ou arquivo) na **melodia em onda quadrada**, pronta para tocar em um **plasma speaker** (mini bobina de Tesla musical) ligado por cabo P2 (3,5 mm) a um notebook.

## O que é e o que não é

A bobina toca **uma nota por vez** como onda quadrada, de baixa fidelidade. Por isso o app não "limpa" a mixagem: ele extrai só a **melodia**, como alguém murmurando, e a gera em onda quadrada dentro da faixa de frequência que a bobina toca bem.

```
link ou arquivo → (trecho início/fim) → (Demucs: isola um stem) → notas (GAME na voz cantada da música, HSPE na voz gravada, Basic Pitch nos instrumentos, ou .mid) → 1 voz por instante
→ áudio: ritmo encaixado na grade do tempo da música → música inteira transposta em oitavas para o meio da faixa
→ oitava pelo contorno dentro da faixa da bobina → onda quadrada 50% (pico -8 dBFS) → WAV + MIDI
```

**Áudio (não .mid):** a transcrição erra o início das notas em dezenas de ms e quebra notas ao acaso, o que numa onda quadrada soa como ritmo torto. Se a música tem pulso firme, o app mede o tempo (rastreador de batidas do librosa, refinado pelos inícios das próprias notas) e encaixa a melodia numa grade de 140–280 ms (colcheia a 126 BPM): uma nota por célula, sempre começando na grade; nota longa vira notas repetidas, como nos arranjos para bobina. Notas do baixo que vazam (mais de 15 semitons abaixo da melodia) são ignoradas. Sem pulso firme (rubato), as notas ficam como transcritas.

**Limitações:** não é hi-fi; em mixagem cheia a transcrição erra e a nota mais aguda nem sempre é a melodia (o app avisa quando mais de 30% do tempo tem notas sobrepostas). Um `.mid` de melodia costuma dar o melhor resultado.

## Instalar com a imagem pronta (Portainer / Raspberry Pi)

Não precisa clonar nem compilar. Há imagens para PC (amd64) e ARM 64 bits (arm64; no Raspberry Pi, `uname -m` deve mostrar `aarch64`):

| Tag | Conteúdo |
|---|---|
| `ghcr.io/dudushy/audio2tesla-coil:lite` | Sem PyTorch: `.mid`, `.nbs`, gravação e transcrição da mixagem (`mix`). Indicada para Raspberry Pi. |
| `ghcr.io/dudushy/audio2tesla-coil:latest` | Completa, com separação de stems (Demucs, RoFormer) e YourMT3+. Pesada: exige bastante memória, disco e CPU. |

**No Portainer:** **Stacks → Add stack**, nome `audio2tesla-coil`, **Web editor**, cole o conteúdo de [`docker-compose.portainer.yml`](docker-compose.portainer.yml), adicione as variáveis abaixo em **Environment variables** e clique em **Deploy the stack**.

| Variável | Padrão | Para que serve |
|---|---|---|
| `COIL_LAN_IP` | vazio | IP do aparelho na rede (ex.: `192.168.0.50`), incluído no certificado HTTPS. Recomendada. |
| `COIL_TAG` | `lite` | `latest` para a versão completa. |
| `COIL_PORT_HOST` | `1337` | Porta no aparelho, se a 1337 estiver ocupada. |
| `COIL_HTTPS` | `1` | `0` desativa o HTTPS (sem microfone ao abrir pelo IP). |

**Só com Docker:** baixe o `docker-compose.portainer.yml` e rode `COIL_LAN_IP=<IP> docker compose -f docker-compose.portainer.yml up -d`.

Abra `https://<IP>:1337` e aceite o aviso do certificado autoassinado (**Avançado → Continuar**).

- Na `lite`, o **Automático** não separa a voz e transcreve a música inteira; **Só a voz** e as partes `other` e `vocals` precisam da versão completa.
- Os dados ficam no volume `coil-data`. Para os cookies do YouTube (veja abaixo): `docker cp cookies.txt <container>:/data/cookies.txt`.
- **Atualizar:** no Portainer, **Editor → Update the stack** com **Re-pull image**; no terminal, `docker compose -f docker-compose.portainer.yml pull` e depois `up -d`.
- A API não tem autenticação: use só em rede confiável.

**Publicar uma versão (mantenedor):** mude `version` no `pyproject.toml` (e `__version__` em `src/coil_prep/__init__.py`, que um teste confere) e faça o merge na main: o workflow Docker publica `X.Y.Z`, `X.Y.Z-lite`, `latest` e `lite` e cria a tag `vX.Y.Z` sozinho. Ou **Actions → Docker → Run workflow** para atualizar só `latest` e `lite` (traz o yt-dlp mais novo). Na primeira publicação, mude a visibilidade do pacote para **Public** em **Packages → audio2tesla-coil → Package settings**.

## Como usar (compilando do código)

Requisitos: [Docker](https://docs.docker.com/engine/install/) com Compose.

```bash
git clone https://github.com/dudushy/audio2tesla-coil && cd audio2tesla-coil
docker compose up --build
```

Ou use `./start.sh` (Linux, macOS, WSL): sobe em segundo plano e **mostra o endereço para copiar** em outros aparelhos da rede. `./start.sh --ip` só mostra os endereços.

**Instalação lenta ou sem rede boa?** O build não baixa mais o TensorFlow: o Basic Pitch roda via ONNX (`onnxruntime`), o mesmo modelo e resultado, ~500 MB instalados em vez de ~2 GB. O maior download restante é o PyTorch (CPU) do Demucs. Opções de build, por variável de ambiente ou arquivo `.env` ao lado do `docker-compose.yml`:

```bash
WITH_SEPARATE=0 docker compose build          # sem Demucs/PyTorch (só 'mix' e .mid; ~300 MB a menos)
PIP_INDEX_URL=https://seu-mirror/simple TORCH_INDEX_URL=https://seu-mirror/whl/cpu docker compose build
```

Com `WITH_SEPARATE=0` a opção de separar stems falha com uma mensagem clara; refaça o build com `WITH_SEPARATE=1` para ter de volta.

Abra **http://localhost:1337** no navegador do notebook ligado à bobina (ou, de outro aparelho da mesma rede, `http://<IP-do-notebook>:1337`; o `./start.sh --ip` mostra o IP). A barra de navegação leva a **Gerar**, **Partituras**, **Soundpad** e **Calibrar** (no celular ela fica embaixo); a tela **Faixa** abre a partir de um resultado. O tema é escuro por padrão e o botão ☀/☾ no topo troca para o claro. Tudo funciona pelo teclado e as telas têm rótulos e anúncios para leitor de tela:

- **Gerar** (`/`): três fontes. **Gravar**: cantarole, assobie ou grave uma música tocando e o app converte como o áudio de um link (**cantarolar/assobiar** mede a frequência de cada nota direto na voz, sem transcritor de música, sem grade rítmica e sem arredondar para o semitom: a nota sai na mesma altura e afinação em que foi cantada; **música tocando** usa as três variações, como um link; até 10 min). Pelo IP da rede o app abre em HTTPS (veja **HTTPS** abaixo), necessário para o microfone. Ou cole o link ou envie um arquivo (áudio, `.mid` ou `.nbs` do Minecraft/Open Note Block Studio, até 100 MB; "Buscar MIDI no BitMidi" lista resultados do bitmidi.com, mas você baixa o `.mid` e o envia, porque o robots.txt dele proíbe `/uploads/`). Para áudio, escolha **quem faz a melodia**: **Automático** (padrão: separa a voz com o Demucs; se a música é cantada, segue a voz e preenche as pausas de 1 s ou mais com os instrumentos; se não, transcreve os instrumentos), **Só a voz** ou **Instrumentos**. Em **Opções avançadas**, marque uma ou várias **formas de conversão** — **Automático**, **Transcrição de notas**, **Afinação exata** (voz ou instrumento solo, só áudio), **Melodia + baixo** (estilo 1 bit, veja abaixo), **Estilo Note Block** (como os conversores de músicas para Minecraft: uma batida a cada 0,1 s, nas 25 notas do note block, altura por FFT com soma harmônica) e **Todas as trilhas** (só `.mid`/`.nbs`) — e as **partes** do áudio (stems `other`, `vocals`, `mix`); cada parte é gerada em cada forma marcada e, se quiser, um **trecho** (`1:30` ou `90`). **Uma ação gera todas**: elas entram na fila (1 por vez, o Demucs usa CPU) e cada cartão aparece lado a lado com player, avisos, parecença medida e 👍/👎. A ★ marca o stem com a melhor média no seu histórico. Com resultados na tela, eles ficam no topo e o formulário recolhe em **Nova geração**. O lote fica aberto ao voltar da edição (`/?batch=<id>`; some se o servidor reiniciar).
- **Faixa** (`/track/<id>`): abre ao clicar em "Abrir no editor". Piano roll para editar (arraste para mover, bordas para a duração, retângulo para selecionar, duplo clique/Desenhar para criar, Ctrl+C/V/D, Delete, Ctrl+Z, Espaço; "Como editar" lista tudo; **Lista de notas** edita altura, início e duração por campos, sem arrastar, e funciona com leitor de tela; no celular, pinça e toque longo), "Aplicar e ouvir", velocidade, estilo da onda, trilha do `.mid`, original, exportar WAV/MP3/MIDI/NBS e avaliação. As edições são registradas como comparação (gerado x final) em `data/feedback.jsonl`.
- **Partituras** (`/scores`): melodia direto das notas, sem separar nem transcrever áudio. No topo, **Buscar em todos os acervos** pesquisa de uma vez, em paralelo, 21 fontes e mostra de onde veio cada resultado e o que ele é: **Sucessos da Billboard**, **Clássicos do rock**, **Bard Music Player**, **Músicas de buzzer**, **OpenScore Lieder** e **Sites de partituras** (veja **Acervos de melodias prontas** abaixo), Lakh MIDI Dataset (MIDI, CC-BY 4.0), MIDIWorld (MIDI), XIVMIDI (arranjos solo de 1 voz, sem licença declarada: uso pessoal), MIDIsite (MIDI, só link: meta-busca que aponta para sites de terceiros), MC Utils (`.nbs`), Note Block World (`.nbs`, só link: baixar exige login no site), Mutopia (partituras clássicas), BitMidi (MIDI, só link: o site proíbe download automático), [Free MIDI Chords](https://github.com/ldrolez/free-midi-chords) (194 progressões de acordes, MIT, refeitas no próprio app como arpejo de 1 voz ou só a nota raiz, em qualquer tom; busque por emoção em português ou inglês, graus e tom, como `Am triste`, `I V vi IV` ou `G alegre raiz`), **Toques de celular** (~11 mil melodias RTTTL dos acervos da [PICAXE](https://picaxe.com/downloads/) e do [FlipperMusicRTTTL](https://github.com/neverfa11ing/FlipperMusicRTTTL), já de 1 voz: o app converte o texto em `.mid`), **MIDIs para bobina e disquete** (~350 arranjos feitos para bobina de Tesla, de [teslaworksumn/tesla-coil-midi](https://github.com/teslaworksumn/tesla-coil-midi), e para drives de disquete, de [coon42/Floppy-Music--midis-](https://github.com/coon42/Floppy-Music--midis-), pensados para poucas vozes), Midis101 (MIDI baixado sob demanda, 1 pedido por vez, sem licença declarada: uso pessoal) **Chorus Encore** (charts de Clone Hero/Rock Band: o app lê só o `notes.mid` do chart e fica com as trilhas que têm nota de verdade, a voz cantada e o teclado; veja **Acervos de jogos de ritmo** abaixo), **BeatSaver** (mapas de Beat Saber: áudio + ritmo marcado à mão) e Outros sites de MIDI (VGMusic, Bach Central, Midikaos e o karaokê UltraStar do USDB, da lista [awesome-midi-sources](https://github.com/albertmeronyo/awesome-midi-sources): só link, uma pesquisa na web restrita a cada site). ▶ baixa e gera; ↗ abre o site. Uma fonte fora do ar não derruba as outras. As 6 últimas buscas ficam como atalhos (**Recentes**, guardadas no navegador), e o texto sobre as fontes fica recolhido em **Sobre os acervos**. Com resultados de vários acervos, a visão **Todos** mostra os 4 primeiros de cada um com **Ver todos**, e os botões de filtro (uma faixa que rola para o lado no celular) mostram um acervo só. Abaixo, **Sem buscar** tem três abas. **Biblioteca**: prateleiras com o que mais se baixa em cada acervo, montadas quando o servidor sobe e atualizadas em segundo plano a cada 6 h (enquanto atualiza, a lista anterior continua na tela): os mais baixados da semana no Midis101, a nº 1 da Billboard de cada ano, os clássicos do rock, os arranjos de 1 voz mais baixados do XIVMIDI, as melodias feitas para buzzer, os 71 MIDIs feitos para bobina de Tesla, as clássicas famosas do Mutopia (com a trilha da melodia já escolhida), os destaques do Beat Saber (mapas com curadoria mais bem avaliados do BeatSaver) e os populares do BitMidi (só link). **Histórico**: tudo o que já foi gerado (de um acervo, link, arquivo enviado ou gravação), guardado no servidor (`data/history.json`), então aparece em qualquer aparelho. **Gerar** e **Inteligente** geram de novo a partir do arquivo já salvo em `data/input`, sem baixar outra vez; o link usa o áudio que o 1º job baixou. **Tirar** só remove da lista. **Enviar**: recebe o `.mid`/`.nbs` (ou o `.txt` do UltraStar) que você baixou de um site que não permite download automático (BitMidi, FreeMIDI, NinSheetMusic, VGMusic, Note Block World) e gera na hora. O app baixa um arquivo por vez, só quando você pede; músicas protegidas são só para uso pessoal.
- **Soundpad** (`/soundpad`): grade que ocupa a tela toda com uma pad por nota (C1–B8, 96 notas), uma cor por oitava (grave embaixo; no celular em pé a grade vira 6 colunas). Toca onda quadrada direto no navegador, no mesmo nível do WAV (-8 dBFS, duty 50%); com **Só as notas calibradas** marcado só aparecem as notas calibradas (desmarcado, todas; as de fora ficam listradas). Várias pads ao mesmo tempo (multitoque ou várias teclas; a bobina foi pensada para 1 nota, teste acordes com volume baixo); arraste para deslizar; no teclado do computador, A W S E D F T G Y H U J K O L tocam e Z/X trocam a oitava. **Instrumento** alterna entre **Pads** e **Piano** (teclado em fileiras de oitavas, grave embaixo). **Toque mínimo** (padrão 0,3 s) faz um toque rápido soar por tempo suficiente para Bluetooth e caixas não engolirem. **Tela cheia** deixa na tela só o instrumento e os botões. **Gravar / Reproduzir** registra o que você toca e **Exportar** gera WAV, MP3, MIDI ou NBS pelo servidor, com a mesma render do pipeline (acordes preservados, -8 dBFS, silêncio inicial cortado). "Só as notas calibradas" também dobra por oitavas, na exportação, as notas fora da faixa calibrada; desmarcado, exporta como tocado. O MP3 usa o ffmpeg do container (com perdas; para a bobina prefira WAV).
- **Calibrar** (`/calibrate`): cada nota de C1 a B8 toca por 2 s, com 3 s de pausa antes da seguinte, e você responde **se ouviu na bobina** (Sim/Não, teclas S/N, R repete; "Terminar aqui" encerra quando acabar o som). Revise as notas e salve: vai para `data/device.json`, e o app passa a usar essas notas (pelo menos 1 oitava entre a mais grave e a mais aguda). Dá para informar a faixa em Hz manualmente. Sem calibragem vale 100–800 Hz.

Avaliações (👍/👎 com motivo) ficam em `data/feedback.jsonl`, com a forma de conversão e as medidas de cada resultado. Num lote com duas ou mais variações prontas, **Esta soou melhor** marca a que você preferiu; comparar ensina mais rápido que avaliar uma por uma.

**O app aprende com as avaliações** (`src/coil_prep/learn.py`). Um modelo pequeno (regressão logística em NumPy, poucos KB, sem arquivo de modelo) estima a chance de 👍 de cada variação pela forma de conversão e pelas medidas do resultado (nota, notas simultâneas, duração das notas, oitavas movidas, voz ou não, pulso). Ele é refeito a partir do `feedback.jsonl` quando o arquivo muda, em milissegundos:
- com 10 avaliações ou mais, o lote mostra **recomendada** na variação que ele acha melhor;
- no **Automático**, quando uma forma tem 5 avaliações ou mais e 10 pontos a mais de chance de 👍 que a padrão, ela passa a ser usada (a variação aparece como "aprendido · …"). O **Inteligente** continua gerando todas as formas, e é ele que mantém o aprendizado testando as outras.
Ele não treina de novo os modelos de separação nem de transcrição: aprende a escolher e a ordenar o que o app já faz. Para recomeçar do zero, apague o `data/feedback.jsonl`.

**Memória:** cada geração roda num processo à parte (`src/coil_prep/worker.py`), que carrega os modelos, gera e termina, devolvendo a memória ao sistema. Parado, o servidor fica em ~70 MB, em vez de 300 MB a 1 GB depois da 1ª geração. Se uma geração passar do limite de memória, só ela falha. `COIL_ISOLATE=0` volta a gerar dentro do servidor (útil para depurar).

- **.mid com várias trilhas:** a melodia costuma passar de um instrumento para outro (riff, voz, ponte). No modo **Automático**, a trilha que mais parece a melodia (toca bastante, não é só acorde, registro médio/agudo, variedade de notas) manda e as outras que também parecem melodia só **preenchem as pausas de 1 s ou mais** dela (baixo e pads de acordes ficam de fora); nunca interrompem a principal e o resultado segue em 1 voz. O seletor "Trilha do MIDI" mostra quantos segundos cada trilha entrou e permite escolher uma só ou "todas misturadas". A faixa calibrada **não descarta notas**: só dobra de oitava; o que some são pausas em que nenhuma trilha de melodia toca e trechos < 60 ms.

- **Verificação objetiva:** `python -m coil_prep.verify musica.mid --min-hz 100 --max-hz 600` gera o WAV e mede, no áudio final, a frequência que soa em cada nota contra a música original: % com som, nota certa (qualquer oitava), nota e oitava certas, contorno (sobe/desce igual), saltos de oitava falsos, afinação em cents e se a nota existe na harmonia. Referência = a voz mais aguda de cada instante. Use para validar qualquer mudança no tratamento das notas. Para comparar com um **resultado esperado** (um áudio que já é a melodia em onda quadrada): `python -m coil_prep.evaluate esperado.mp3 gerado.wav` confere a tocabilidade do WAV (1 voz, faixa, duty 50%, pico -8 dBFS) e mede F1 por nota (início ±50 ms, altura ±50 cents, via `mir_eval`), erro de oitava e % do tempo com a nota certa.

O áudio toca **no navegador**, então sai pela saída P2 do notebook, a mesma da bobina. **Comece com o volume BAIXO.**

- O 1º uso baixa os pesos do Demucs; a separação roda em **CPU** e leva alguns minutos por música. O resultado fica em cache: testar outro stem do mesmo arquivo é mais rápido.
- Os dados ficam em `./data` (`input/`, `separated/`, `output/`; ignorados pelo git). Os pesos do Demucs ficam em um volume Docker (`coil-cache`).
- **Melodia de várias trilhas:** a trilha principal fica inteira e as pausas dela (1 s ou mais) são preenchidas por outras vozes de melodia, mesmo que toquem pouco; nas pausas longas (2 s ou mais) que ainda sobrarem entra o baixo. Acordes e pads nunca entram.
- **Downloads** do editor saem com nome legível (ex.: `A Little Piece of Heaven - estilo Note Block.nbs`).
- **Arquivos `.nbs` (Minecraft):** cada camada vira uma trilha, como num `.mid`; instrumentos com oitava própria (contrabaixo, flauta, sino...) são corrigidos e percussão fica de fora. O `.nbs` exportado usa harpa, 10 tiques por segundo e as 25 notas do note block (o que não cabe muda de oitava).
- **Altura original:** a música só muda de oitava se não couber na faixa calibrada (e então o mínimo necessário).
- **Separadores e transcrição avançada** (em Gerar → Opções avançadas, combináveis; tempos medidos num PC de 6 núcleos sem GPU, para 30 s de música):
  - **Demucs** (~24 s), **Demucs fino** (`htdemucs_ft`, ~90 s, menos vazamento) e **RoFormer** (Mel-Band RoFormer pelo [python-audio-separator](https://github.com/nomadkaraoke/python-audio-separator), ~112 s, o melhor para isolar a voz; nas outras partes usa o Demucs).
  - Partes **piano** e **guitar** pelo Demucs de 6 partes (`htdemucs_6s`, ~23 s).
  - Forma **Voz da música (RMVPE)**: mede a melodia cantada direto na música ([RMVPE](https://github.com/Dream-High/RMVPE), pesos MIT do projeto RVC, em ONNX; ~0,05 s por segundo de áudio) com a mesma limpeza de notas e sílabas da afinação exata.
  - **Voz cantada (GAME)**: quando a melodia vem da voz separada da música (**Automático**, **Melodia + baixo** e **vocals · afinação exata**), as notas são lidas pelo [GAME](https://github.com/openvpi/GAME), um modelo treinado para achar onde cada nota cantada começa e acaba, em ONNX (46 MB; ~0,08 s por segundo de áudio). Em 13 músicas do conjunto de teste do [MIR-ST500](https://github.com/york135/singing_transcription_ICASSP2021), com a voz separada pelo Demucs, ele acertou 68% das notas e ficou 86% do tempo na nota certa, contra 35% e 69% do medidor de altura com regras usado antes (que continua como reserva se o modelo não puder ser baixado). `COIL_GAME=off` desliga; `COIL_GAME=medium` ou `large` trocam o tamanho, sem ganho medido. A semente é fixa: a mesma música dá as mesmas notas.
  - **Voz gravada (HSPE)**: cantarolar, assobiar e a afinação exata fora da voz separada medem a altura com o [HSPE](https://github.com/IAHispano/HSPE) (ONNX de 6,6 MB). Na voz limpa do [Vocadito](https://zenodo.org/records/5578807) ele empata com o SwiftF0 usado antes (72% x 70% das notas); com acompanhamento no mesmo volume da voz acerta 66% contra 50% e soa fora de hora 5% do tempo contra 15%. O SwiftF0 fica de reserva.
  - Forma **YourMT3+** (pelo [mt3-infer](https://github.com/openmirlab/mt3-infer)): transcrição de vários instrumentos, mais precisa que o Basic Pitch em música cheia; ~1 s por segundo de áudio.
  - Os modelos baixam na 1ª vez para o volume de cache, com retomada se a conexão cair: RoFormer 913 MB, YourMT3+ 536 MB, RMVPE 362 MB, GAME 46 MB, HSPE 6,6 MB. `WITH_MT3=0` no build deixa o YourMT3+ de fora.
- **Notas da bobina:** ao gerar, cada nota é movida por oitavas para uma nota ouvida na calibragem (se nenhuma oitava dela foi ouvida, fica dentro da faixa). O editor de faixa permite qualquer nota entre a mais grave e a mais aguda.
- **Rede local:** o compose publica a porta **1337** em `0.0.0.0`, então celulares/PCs da mesma rede acessam o app. A API não tem autenticação e baixa vídeos a pedido: use só em rede confiável e não faça port-forward no roteador. Para voltar a só-local: `COIL_BIND=127.0.0.1 docker compose up -d`. Se o firewall do host bloquear (ex.: `sudo ufw allow 1337/tcp`), libere a porta.
- **HTTPS:** a porta 1337 atende `http` e `https`. Abrir uma página por `http://<IP>:1337` leva a `https://<IP>:1337`, porque o navegador só libera o microfone em endereço seguro (`http://localhost:1337` continua em HTTP). O certificado é autoassinado, criado na 1ª execução em `data/tls/`: cada aparelho mostra um aviso na primeira vez (**Avançado → Continuar**). Se o IP mudar, o `./start.sh` gera outro e o aviso volta. Para desativar: `COIL_HTTPS=0`.
- **Windows + WSL em modo de rede `mirrored`:** `localhost` funciona, mas o firewall do WSL bloqueia os outros aparelhos. Libere uma vez com `./start.sh --liberar-firewall` (abre o aviso de administrador do Windows; a regra vale só para a porta TCP 1337) ou rode num PowerShell como administrador: `New-NetFirewallHyperVRule -Name 'audio2tesla-coil-1337' -DisplayName 'audio2tesla-coil (1337)' -Direction Inbound -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -Protocol TCP -LocalPorts 1337 -Action Allow`. Para desfazer: `Remove-NetFirewallHyperVRule -Name 'audio2tesla-coil-1337'`. Teste de **outro** aparelho: nesse modo o próprio PC pode não abrir o IP da rede.
- Áudio sai no aparelho que abriu a página, não no servidor.

### Melodia + baixo (estilo 1 bit)

Forma de conversão inspirada nas versões "1 bit" de músicas conhecidas: um som só, que alterna a melodia com toques curtos do baixo. Funciona com áudio (precisa do Demucs, versão completa) e com `.mid`/`.nbs`.

- **Áudio:** uma passada do Demucs separa voz, baixo, bateria e o resto. A melodia sai como no **Automático** (a voz, se a música é cantada; senão, os instrumentos sem voz, baixo e bateria). Notas da mesma frase são ligadas: a falha de menos de 0,15 s entre elas vira só a articulação.
- **`.mid`/`.nbs`:** a melodia combinada das trilhas e, como baixo, a trilha mais grave que não é só acordes.
- **Onde o baixo entra:** nas pausas da melodia de 0,15 s ou mais (toque de até 0,35 s) e no meio das notas longas (de 0,5 s ou mais), como um toque de 0,1 s no tempo em que o baixo ataca. Na melodia encaixada na grade rítmica, o toque substitui uma repetição da mesma nota, nunca duas seguidas. A melodia nunca é cortada no ataque, e o baixo fica na oitava mais grave da faixa calibrada.
- **Medições** (voz do Vocadito com acompanhamento sintético): ligar as frases aumentou o tempo com a nota certa de 80% para 82%, sem mudar nenhuma altura. A nota mais grave transcrita pelo Basic Pitch acertou o baixo em 71% das batidas e errou em 6%. Corrigir oitavas, deslizes e notas fora do tom piorou o acerto, por isso ficou de fora.

Código: `src/coil_prep/arrange.py`.

### Inteligente (testa várias e dá nota)

Em **Quem faz a melodia?**, a opção **Inteligente** gera 6 versões da mesma música com formas diferentes: **automático**, **melodia + baixo**, **vocals · afinação exata**, **vocals · transcrição**, **other · transcrição** e **mix · estilo Note Block**. Cada uma recebe uma **nota de 0 a 10**, e o cartão com a maior ganha o selo **maior nota**. Demora bem mais que uma versão só, mas o Demucs separa a música uma vez e as outras versões reaproveitam a separação. Sem o Demucs (imagem leve) são 3 versões, todas da mixagem: transcrição, afinação exata e Note Block. Para `.mid`/`.nbs` (pela API) são trilhas automáticas, todas as trilhas, Note Block e melodia + baixo.

- **A nota é a mesma régua para todas.** A parecença de cada cartão compara o resultado com a parte que ele usou, então não serve para comparar formas. A nota compara todas com uma referência só: a voz separada, se a música é cantada; senão, a mixagem. Em `.mid`/`.nbs`, a referência é a melodia automática do arquivo. A cada 23 ms, a referência dá a nota mais forte (soma dos harmônicos, em qualquer oitava). A nota é a parte do tempo em que a bobina toca essa nota, ou fica em silêncio quando a melodia some.
- **Medições** (14 trechos do Vocadito cantados e os mesmos trechos tocados por um instrumento sintético, os dois com acompanhamento). Ficar com a forma de maior nota deixou a bobina **62%** do tempo na nota certa, contra 48% usando sempre o automático (+14 pontos ±5); o máximo possível, escolhendo sempre a melhor, era 65%. Ficou igual ou melhor que o automático em 25 de 28 trechos. Na música cantada o ganho é pequeno (79% contra 76%); no instrumental é grande (45% contra 19%), porque o automático transcreve os instrumentos e pega notas do acompanhamento. A parecença antiga não serviu como régua: correlação ~0 com o acerto.
- É uma medida automática, não substitui o ouvido: ouça as versões antes de escolher.

Código: `src/coil_prep/grade.py`.

### Acervos de jogos de ritmo (Beat Saber, Clone Hero, UltraStar)

Jogos de ritmo têm acervos enormes de músicas populares feitos por fãs. Cada um guarda uma coisa diferente:

- **BeatSaver (Beat Saber):** o mapa **não tem altura de nota**, só o instante de cada bloco (em batidas), a posição numa grade 4x3, a cor do sabre e a direção do corte. Em compensação, vem com o áudio da música e com o ritmo marcado à mão por uma pessoa, já sincronizado. O app baixa o `.zip`, converte as batidas em segundos (com o mapa de tempo do `BPMInfo.dat` ou as mudanças de BPM do mapa) e usa os blocos da dificuldade mais densa como **grade**: cada intervalo entre dois blocos vira no máximo uma nota, com a altura que mais soa nele na transcrição do áudio (forma **ritmo do Beat Saber**). Onde o mapa para (introdução sem blocos, ponte), a transcrição fica como está. A grade fica salva ao lado do áudio (`<áudio>.beats.json`), então gerar de novo pelo histórico ou cortar um trecho continuam usando o mapa. Pela biblioteca, o BeatSaver gera no modo **Inteligente**, que inclui o ritmo do mapa em `other` e na mixagem e destaca a maior nota.
  - **Medições** (3 mapas: Megalovania, Enemy e Rasputin, com a nota do Inteligente): em `other`, o ritmo do mapa ganhou da grade de pulso nos três (0,34 → 0,40 em Megalovania, 0,11 → 0,13 em Enemy, 0,25 → 0,33 em Rasputin); na mixagem, ganhou em 2 de 3 (0,29 → 0,34 e 0,36 → 0,42) e perdeu no Enemy (0,41 → 0,35). Na voz de música cantada, recortar nas batidas do mapa **piorou** a nota (o mapa marca bateria e instrumentos, não as sílabas), por isso o Inteligente não usa o mapa na voz. São só 3 músicas: ouça as versões.
- **Chorus Encore (Clone Hero / Rock Band):** os charts em MIDI trazem `PART VOCALS`, a melodia cantada como notas MIDI de verdade (alturas 36 a 84, uma por sílaba), e às vezes o teclado com as alturas reais (Pro Keys). O app lê só o cabeçalho do pacote `.sng` e o `notes.mid` (uns 200 KB, com pedidos de intervalo, sem baixar o áudio) e monta um `.mid` só com essas trilhas; guitarra e bateria são posições de botão, não notas, e ficam de fora. Só aparecem na busca os charts com a voz; um chart só com a letra (sem altura) dá erro ao gerar.
- **UltraStar (karaokê):** o `.txt` de uma música tem a melodia cantada sílaba a sílaba, com altura e duração. O maior acervo (USDB) exige conta até para buscar, então o app só abre a pesquisa: entre, baixe o `.txt` e envie em **Gerar** ou na aba **Enviar** de Partituras. O app converte em `.mid` (uma trilha por voz nos duetos; notas faladas e livres ficam de fora).

São arranjos e áudio de músicas protegidas: só para uso pessoal. Código: `src/coil_prep/beatsaver.py`, `beatgrid.py`, `encore.py` e `ultrastar.py`.

### Acervos de melodias prontas

Acervos em que a melodia já vem em uma voz, ou com a voz separada. O app baixa um arquivo por vez, só quando você pede, e não guarda nenhuma música no repositório nem na imagem. As composições têm direitos autorais: uso pessoal.

- **Sucessos da Billboard** ([BiMMuDa](https://github.com/madelinehamilton/BiMMuDa)): a melodia principal das 5 músicas mais tocadas de cada ano, de 1950 em diante, transcrita à mão. Busque por título, artista ou ano. O repositório não declara licença.
- **Clássicos do rock** ([Rock Corpus](https://rockcorpus.midside.com/)): a melodia cantada de ~190 músicas da lista das 500 maiores da Rolling Stone, transcrita de ouvido por Trevor de Clercq e David Temperley (transcrições CC BY 4.0). O app lê o formato de texto deles (graus da escala por compasso) e usa os tempos da gravação original, então o andamento sai como no disco. Só o início de cada nota é anotado: a nota dura até a seguinte. O zip (673 KB) é baixado uma vez, com 10 s entre os pedidos, como o `robots.txt` do site pede.
- **Bard Music Player** ([bardmusicplayer.com/midis](https://bardmusicplayer.com/midis)): ~8,6 mil MIDIs de pop, rock, anime e jogos arranjados por fãs para os bardos do FFXIV, pela API pública do site (busca no título e no artista, 1 pedido por segundo). Os arranjos solo já são uma voz. Sem termos nem licença declarados.
- **Músicas de buzzer** ([robsoncouto/arduino-songs](https://github.com/robsoncouto/arduino-songs) e [hibit-dev/buzzer](https://github.com/hibit-dev/buzzer), MIT): ~95 melodias escritas para o buzzer do Arduino, o mesmo tipo de som da bobina. O app lê as notas do `.ino` e gera o `.mid`.
- **OpenScore Lieder** ([OpenScore/Lieder](https://github.com/OpenScore/Lieder), CC0): ~1,4 mil canções do século XIX para voz e piano, em MusicXML. A linha da voz é a melodia.
- **Sites de partituras** (só link): MuseScore, Flat.io, Music Box Maniacs, Ichigo's, VGLeadSheets, IMSLP, Musica Brasilis, abcnotation.com, Cyber Hymnal e National Anthems proíbem ou impedem o download automático, ou não têm termos conferidos. O app não acessa esses sites: abre uma pesquisa na web restrita a cada um, e você baixa o arquivo e envia.

Ficaram de fora: The Session (a licença dos dados proíbe processar o material com modelos de linguagem), e PDMX, NES-MDB e Hooktheory, que pedem um índice local de centenas de MB. Código: `src/coil_prep/bimmuda.py`, `rockcorpus.py`, `bmpmidi.py`, `buzzersongs.py`, `openscore.py`, `sitelinks.py` e `gitrepo.py`.

### Partituras e melodias em texto (MusicXML, ABC, RTTTL, código de bipe)

Além de `.mid` e `.nbs`, o envio de arquivo (em **Gerar** e na aba **Enviar** de Partituras) aceita formatos que já trazem as notas escritas. Cada um vira um `.mid` ao chegar e segue como qualquer arquivo de notas:

- **MusicXML** (`.musicxml`, `.xml` e o compactado `.mxl`): o formato de troca dos editores de partitura (MuseScore, Sibelius, Finale, Dorico) e a saída dos programas que leem partitura em PDF ou foto. Cada parte vira uma trilha, e cada pauta de uma parte também (as duas mãos do piano saem separadas). São lidos acidentes, ligaduras, acordes, vozes, instrumentos transpositores, mudanças de andamento, ritornelos e casas de 1ª/2ª vez. Ficam de fora apojaturas, notas de guia, percussão sem altura e os saltos D.C., D.S. e coda.
- **ABC** (`.abc`): melodias em texto dos acervos de música tradicional (abcnotation.com). São lidos tom e modo, oitavas, durações, ritmo pontuado, quiálteras, ligaduras, acordes, várias vozes, ritornelos e casas. De um arquivo com várias músicas, só a primeira é usada.
- **RTTTL** (`.rtttl`): toques de celular, já de uma voz só.
- **Código de bipe** (`.ino`, `.gcode` ou colado): melodias de uma voz como as pessoas publicam em fóruns. Do **Arduino**, o vetor `melody[]` com `NOTE_E5, 8, ...` e o `tempo` (figura negativa é pontuada), ou os dois vetores do exemplo toneMelody (`melody[]` e `durations[]`); do **`beep`** do Linux, `-f` (Hz), `-l` (ms), `-n`, `-r`, `-d`/`-D` e `sleep`; do **G-code**, `M300 S<Hz> P<ms>` e a pausa `G4`.
- **`.kar`**: o karaokê em MIDI entra como `.mid` (a melodia costuma vir numa trilha separada).
- **`.txt`**: o app descobre pelo conteúdo se é UltraStar, RTTTL, ABC ou código de bipe.

Na aba **Enviar** também dá para **colar a melodia** em RTTTL, ABC ou código de bipe, sem salvar arquivo. Partitura em **PDF ou foto** ainda não é lida: abra no editor de partituras e exporte como MusicXML ou MIDI.

Na linha de comando, sem abrir o app: `python -m coil_prep.importers partitura.mxl saida.mid`. Os leitores foram conferidos nota a nota contra o [music21](https://www.music21.org/) em partituras e melodias reais. Código: `src/coil_prep/importers.py`, `musicxml.py`, `abcnotation.py`, `tonetext.py` e `notation.py`.

### Andamento e previsão

Enquanto gera, cada variação mostra a etapa atual (baixar, cortar, separar com o Demucs, extrair a melodia, dar a nota, gerar a onda), uma barra de andamento, o tempo decorrido e uma previsão do tempo restante. Num lote com mais de uma variação aparece também uma barra geral ("Gerando a variação 3 de 6"), que conta as variações de outra música ainda na fila e as separações já feitas por uma variação anterior (essas vêm do cache e não custam de novo). O editor da faixa mostra a mesma barra.

O download e o Demucs informam quanto já fizeram, e a barra segue esse valor. Nas outras etapas, a previsão usa a velocidade desta máquina: cada etapa leva `base + taxa × duração da música`, e a taxa é aprendida a cada geração e gravada em `data/timings.json` (apagar o arquivo volta aos valores iniciais). Na primeira vez numa máquina nova a previsão sai um pouco alta (os valores iniciais têm folga para computadores mais lentos) e se acerta já no segundo uso: numa música de 3 min, o lote inteligente ficou a 10–15% do tempo real a partir dos primeiros 10 s. Quando o app baixa um modelo pela primeira vez (RMVPE, YourMT3+), essa espera não entra na conta. Código: `src/coil_prep/progress.py`.

### Estilo da onda (timbre)

Uma quadrada monofônica tem timbre fixo; o que dá para variar é o **duty** (largura do pulso, muda os harmônicos) e a **articulação** (quanto de cada nota soa: legato x staccato). Depois de gerar, o app mede a parecença do WAV com o original (o áudio/stem, ou as notas do `.mid`): nota certa, início das notas, envelope de energia e brilho (centroide espectral), e escolhe o melhor entre alguns presets. O padrão é sempre o clássico (quadrada de 50%, a onda que a bobina já tocou bem); o preset "Automático" usa o melhor score da busca e os demais ficam para experimentar em "Estilo da onda". O score é um proxy medido no computador, **não** substitui o teste de ouvido (duty ≠ 50% e notas encurtadas ainda não foram validados na bobina). Código: `src/coil_prep/fidelity.py`.

### Baixar de links

O download usa o [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense) e converte para WAV 44,1 kHz, o formato de trabalho (a fonte do YouTube já é Opus/AAC; passar por MP3 só adicionaria perda). Baixe só conteúdo que você tem direito de usar: os termos do YouTube restringem downloads fora dos meios oficiais. O yt-dlp quebra quando o YouTube muda; atualize com `docker compose build --no-cache`. Nunca versione áudio.

**Links do Spotify** (`open.spotify.com/track/…`): o áudio do Spotify é protegido por DRM e o app **não** o baixa. Da página pública da faixa ele lê só o título, o artista e a duração (sem conta nem chave de API), procura a mesma gravação no YouTube e segue com o link do vídeo. A escolha exige o título e o artista, aceita no máximo 20 s de diferença na duração e descarta ao vivo, cover, karaokê, remix e afins, a não ser que o título do Spotify também diga isso. Se nada servir, o app avisa em vez de gerar a música errada; o título do vídeo escolhido aparece no lote para você conferir. Álbum, playlist, podcast e link curto (`spotify.link`) não são aceitos. A qualidade é a do YouTube: o WAV é só o formato de trabalho. Código: `src/coil_prep/spotify.py`.

### "Sign in to confirm you're not a bot"

O YouTube às vezes exige login para baixar (comum em rede com IP "suspeito", como VPN, 4G ou datacenter). A solução é fornecer cookies do YouTube:

1. Abra uma **janela anônima**, faça login no YouTube e, **na mesma aba**, acesse `youtube.com/robots.txt` (deixe só essa aba anônima aberta).
2. Exporte os cookies de `youtube.com` no formato Netscape com uma extensão, como a **"Get cookies.txt LOCALLY"** (Chrome) ou a "cookies.txt" (Firefox). Cuidado: a extensão "Get cookies.txt" **sem** "LOCALLY" foi reportada como malware.
3. Feche a janela anônima (para a sessão nunca ser reaberta) e salve o arquivo como `data/cookies.txt`. O app o usa sozinho, sem reiniciar.

Avisos: (a) o yt-dlp avisa que usar sua conta pode causar **banimento temporário ou permanente**; prefira uma **conta secundária/descartável** e poucos downloads; (b) o arquivo dá acesso à sessão da conta, então **nunca o versione** (`data/` e `cookies.txt` já estão no `.gitignore`). Fontes: [FAQ](https://github.com/yt-dlp/yt-dlp/wiki/FAQ) e [Extractors](https://github.com/yt-dlp/yt-dlp/wiki/Extractors) do yt-dlp. Se ainda falhar, rode `docker compose build --no-cache` para pegar a versão mais nova do yt-dlp. Alternativa sem cookies: baixe o áudio por outro meio e **envie o arquivo** na aba "Arquivo".

## ⚠️ Segurança

Alta tensão e arco de plasma: siga as instruções do fabricante, mantenha longe de crianças, eletrônicos e materiais inflamáveis, e comece sempre com o volume do notebook baixo.

## Desenvolvimento

O servidor é Python (FastAPI, em `src/coil_prep/`) e o frontend é Angular com o design system [`@shyland-dev/ui`](https://www.npmjs.com/package/@shyland-dev/ui) (em `frontend/`). O Docker compila os dois; para rodar fora dele, compile o frontend uma vez antes de subir o servidor (sem isso as páginas respondem 503 com a instrução).

```bash
# frontend: Node 26 (versão em frontend/.nvmrc)
cd frontend && npm ci
npm run build                                          # grava em src/coil_prep/web/static/ (fora do git)
npm run lint && npm test
cd ..

# servidor
uv venv --python 3.11 && source .venv/bin/activate     # Basic Pitch exige Python 3.10 ou 3.11
uv pip install -e ".[dev]"                             # + ".[midi,separate]" para áudio e Demucs
ruff check . && pytest
COIL_DATA=./data uvicorn coil_prep.web.app:create_default_app --factory --reload --port 1337
```

**Mexendo no frontend:** com o servidor na porta 1337, rode `npm start` em `frontend/` e abra `http://localhost:4200`; a página recarrega a cada mudança e `/api` vai para o servidor.

| Pasta em `frontend/src/` | Conteúdo |
|---|---|
| `app/pages/` | uma pasta por tela: `generate`, `track` (com o piano roll), `scores`, `soundpad`, `calibrate` |
| `app/core/` | API, teoria musical, som no navegador, gravação, anúncios para leitor de tela |
| `app/shared/` | componentes usados em mais de uma tela |
| `styles/` e `styles.scss` | recortes de tela e ajustes globais; cores, fontes e espaços vêm da lib |

O `npm run lint` também confere o CSS: medidas só com `calc(var(--shy-responsive-unit) * N)` e propriedades por extenso, sem shorthands.

Extras: `[midi]` (Basic Pitch com TensorFlow; fixa `numpy<2` e `setuptools<81`), `[midi-onnx]` (as mesmas dependências sem TensorFlow; rode depois `pip install --no-deps basic-pitch==0.4.0`, como o Docker faz) e `[separate]` (Demucs + PyTorch, vários GB). Sem eles, `.mid` e `mix` funcionam. Os testes geram áudio sintético; **nunca commite música ou áudio com copyright** (o `.gitignore` bloqueia mp3/wav/flac/mid/ogg).

## Créditos

- [Demucs](https://github.com/adefossez/demucs) (MIT), separação de stems
- [Basic Pitch](https://github.com/spotify/basic-pitch) (Apache-2.0, Spotify), áudio → MIDI
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense), download de áudio
- [GAME](https://github.com/openvpi/GAME) (código MIT, pesos CC BY-NC-SA 4.0), notas da voz cantada
- [HSPE](https://github.com/IAHispano/HSPE) (código MIT, pesos de uso não comercial) e [SwiftF0](https://github.com/lars76/swift-f0) (MIT), altura da voz
- [Angular](https://angular.dev) (MIT) e [`@shyland-dev/ui`](https://www.npmjs.com/package/@shyland-dev/ui), interface
- [BSMG wiki](https://bsmg.wiki/mapping/map-format) (formato dos mapas de Beat Saber) e [GuitarGame_ChartFormats](https://thenathannator.github.io/GuitarGame_ChartFormats/) (formato do `notes.mid` do Rock Band/Clone Hero): referência de formato, nenhum código foi reutilizado
- [midi2tesla](https://github.com/yspacedev/midi2tesla): referência de ideia, nenhum código foi reutilizado

## Licenças de terceiros

O código do projeto é MIT. A imagem e os modelos usam componentes de terceiros; confira antes de redistribuir. Os pesos **não vão dentro da imagem**: cada um é baixado na primeira vez que é usado, para o volume `/cache`. Verificado em 30/11/2026, exceto onde indicado.

| Componente | Onde entra | Licença | Observação |
|---|---|---|---|
| Demucs (fork `adefossez`, 4.1.0) | stems (`demucs`, `demucs_hq`, piano, guitarra) | MIT | no aarch64 fica a 4.0.1 (o `sphn` da 4.1 não tem wheel) |
| Basic Pitch | áudio → notas | Apache-2.0 | modelo ONNX vem no pacote |
| `audio-separator` + Mel-Band RoFormer (Kimberley Jensen) | stem de voz (`roformer`) | código MIT; **pesos: não verificado** | baixados do release do `python-audio-separator`. Pesquisa externa diz que o autor relicenciou de GPL-3.0 para MIT em 22/04/2026, mas um wrapper ainda rotula CC-BY-NC-SA-4.0. Confirme no model card antes de redistribuir a imagem com esse stem |
| RMVPE (ONNX de `lj1995/VoiceConversionWebUI`) | forma `vocalpitch` | código Apache-2.0; **pesos: não verificado** | repositório do RVC, sem licença declarada no arquivo do modelo |
| `mt3-infer` + YourMT3+ | forma `mt3` (imagem full) | wrapper MIT; **ambíguo** | o repositório original do YourMT3 declara GPL-3.0, mas os arquivos copiados para o `mt3-infer` trazem cabeçalho Apache-2.0. Desligue com `--build-arg WITH_MT3=0` se isso for um problema para você. Os dados de treino incluem MAESTRO (não comercial) |
| [GAME](https://github.com/openvpi/GAME) 1.0.3 (Team OpenVPI) | notas da voz cantada separada (`auto`, `melobass`, `exact` em `vocals`) | código MIT; **pesos CC BY-NC-SA 4.0** | uso não comercial; zip ONNX baixado da release do GitHub. O laço de inferência em `game.py` segue o `ONNX.md` do projeto. Verificado em 02/01/2027 |
| [HSPE](https://github.com/IAHispano/HSPE) 2.1.0 (IAHispano) | altura da voz gravada (`exact`) | código MIT; **pesos só para pesquisa e uso não comercial** | treinado com bases de uso não comercial (GTSinger); ONNX baixado do Hugging Face numa revisão fixa. Verificado em 02/01/2027 |
| [SwiftF0](https://github.com/lars76/swift-f0) | reserva do HSPE | MIT | modelo ONNX de 135 KB vem no pacote |
| yt-dlp | download | Unlicense | veja o aviso sobre os termos do YouTube acima |
| free-midi-chords (Ludovic Drolez) | lista de progressões em `chordpacks_data.py` | MIT | aviso de copyright mantido no arquivo; os MIDIs são gerados pelo app, nada é baixado |

Modelos avaliados e **não** usados por causa da licença: MuScriptor e SOME (pesos CC BY-NC), Essentia/Melodia (AGPL-3.0), PESTO (LGPL-3.0), FTANet (sem licença).

## Licença

[MIT](LICENSE)
