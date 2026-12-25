# Adaptação JLSoft – plano de implementação e validação
Objetivo: coletar dados oficiais da Câmara de Jaú sem alterar a publicação existente até testar uma coleta integral.
1. Coletar composição atual na página oficial e dados de autoria e ementa no JLSoft; preservar identificadores de origem; rejeitar páginas repetidas/inesperadas. Testar normalização, datas, autor ambíguo e paginação.
2. Coletar despesas pagas no Portal de Transparência Fiorilli, conferir entidade, exercício, valores acumulados por corte e deduplicação; calcular diferenças mensais em centavos, nunca expor identificadores individuais.
3. Integrar fonte explicitamente configurada ao robô e ajustar apenas textos de fontes/limitações. Sem votos ou faltas sem evidência; sem inventar datas de mandato.
4. Testar em checkout isolado, unidade, consulta real e geração local; conferir contagens e links. Push para branch separada; validar fluxo GitHub antes de merge/deploy. Não usar ACEITAR_QUEDA.
