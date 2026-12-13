"""Selected public job documents from omkarcloud/xing-scraper aae1a4c, MIT (portal_LICENSE.txt)."""

JOBSEARCHBYQUERY = """
query JobSearchByQuery($query: JobSearchQueryInput!, $consumer: String!, $offset: Int, $limit: Int, $sort: String, $sincePeriod: SincePeriod, $returnAggregations: Boolean = true) {
  jobSearchByQuery(query: $query, consumer: $consumer, offset: $offset, limit: $limit, sort: $sort, sincePeriod: $sincePeriod, searchMode: SEMANTIC, returnAggregations: $returnAggregations) {
    boundedTotal { total bound countType }
    searchQuery {
      body {
        keywords
        location { text radius city { id name } }
        filterCollection {
          ... on JobFilterRemoteOption { entityId remoteOption { localizationValue } }
          ... on JobFilterCompany { entityId company { companyName } }
          ... on JobFilterEmploymentType { entityId employmentType { localizationValue } }
          ... on JobFilterCareerLevel { entityId careerLevel { localizationValue } }
          ... on JobFilterDiscipline { entityId discipline { localizationValue } }
          ... on JobFilterIndustry { entityId industry { localizationValue } }
          ... on JobFilterCountry { entityId country { localizationValue } }
          ... on JobFilterCity { entityId city { name } }
          ... on JobFilterSalary { min max }
        }
      }
    }
    collection {
      position
      descriptionHighlight
      jobDetail {
        __typename
        ... on UnauthorizedJob { id reason }
        ...JobTeaser
      }
      matchingHighlightsV2 {
        highlight { type localization { localizationValue } }
      }
    }
    aggregations {
      employmentTypes { id count employmentType { localizationValue } }
      careerLevels { id count careerLevel { localizationValue } }
      disciplines { id count discipline { localizationValue } }
      industries { id count industry { localizationValue } }
      countries { id count country { localizationValue } }
      cities { id count city { name } }
      remoteOptions { id remoteOption { localizationValue } }
    }
  }
}

fragment Salary on Salary { currency amount }
fragment SalaryRange on SalaryRange { currency minimum maximum }
fragment SalaryEstimate on SalaryEstimate { currency minimum maximum median }

fragment JobTeaser on VisibleJob {
  id
  slug
  url
  title
  activatedAt
  refreshedAt
  activeUntil
  paid
  topJob
  prioritized
  redirectsToThirdPartyUrl
  language
  jobCode
  remoteOptions
  employmentType { id localizationValue }
  careerLevel { id localizationValue }
  discipline { id localizationValue }
  industry { id localizationValue }
  location { city cityId region zipCode country { countryCode localizationValue } }
  locations { city region zipCode country { countryCode localizationValue } }
  companyInfo {
    companyNameOverride
    company {
      id
      companyName
      companySize
      industry { id localizationValue }
      links { public }
      logos { logo128px }
      kununuData { ratingAverage recommendationRate ratingCount }
    }
  }
  salary { ...Salary ...SalaryRange ...SalaryEstimate }
  application {
    __typename
    ... on UrlApplication { applyUrl }
    ... on EmailApplication { applyEmail }
  }
  summary: summaryV2 { content { introduction keyResponsibilities qualifications } }
}
"""

GETJOBDETAILS = """
query GetJobDetails($slug: String!) {
  job(slug: $slug, enableTemplateData: true, enableXingCustomApplication: true) {
    __typename
    ... on UnauthorizedJob { id reason }
    ... on VisibleJob {
      ...JobTeaser
      keywords
      location { street }
      locations { street }
      screenOutCriteria { euWorkEligibility languageSkillsGerman }
      application {
        ... on JobXingApplication { applyServiceSettings { loggedoutApplicationsEnabled } }
        ... on JobXingCustomApplication { applyServiceSettings { loggedoutApplicationsEnabled } }
        ... on MessageApplication { contactUserId }
      }
      companyInfo {
        company {
          companySizeRange { min max }
          employeesCount
          address { street city country { countryCode localizationValue } }
          logos { logo256px }
          kununuData { companyProfileUrl }
        }
      }
      description {
        __typename
        ... on HtmlDescription { content }
        ... on ExternalUrlDescription { url proxyUrl htmlContent }
        ... on TemplateData {
          genericDescription
          companyDescriptionTitle companyDescriptionContent
          responsibilityTitle responsibilityContent
          skillsTitle skillsContent
          weOfferTitle weOfferContent
          contactInfoTitle contactInfoContent
          headerImage footerImage
          videoUrls { youtube vimeo }
          socialUrls { website facebook twitter youtube xing instagram pinterest tiktok kununu }
        }
      }
    }
  }
}

fragment Salary on Salary { currency amount }
fragment SalaryRange on SalaryRange { currency minimum maximum }
fragment SalaryEstimate on SalaryEstimate { currency minimum maximum median }

fragment JobTeaser on VisibleJob {
  id
  slug
  url
  title
  activatedAt
  refreshedAt
  activeUntil
  paid
  topJob
  prioritized
  redirectsToThirdPartyUrl
  language
  jobCode
  remoteOptions
  employmentType { id localizationValue }
  careerLevel { id localizationValue }
  discipline { id localizationValue }
  industry { id localizationValue }
  location { city cityId region zipCode country { countryCode localizationValue } }
  locations { city region zipCode country { countryCode localizationValue } }
  companyInfo {
    companyNameOverride
    company {
      id
      companyName
      companySize
      industry { id localizationValue }
      links { public }
      logos { logo128px }
      kununuData { ratingAverage recommendationRate ratingCount }
    }
  }
  salary { ...Salary ...SalaryRange ...SalaryEstimate }
  application {
    __typename
    ... on UrlApplication { applyUrl }
    ... on EmailApplication { applyEmail }
  }
  summary: summaryV2 { content { introduction keyResponsibilities qualifications } }
}
"""
