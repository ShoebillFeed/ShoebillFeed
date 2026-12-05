import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { learningApi } from "../api/learning";

const PROFILE_KEY = ["learning", "profile"];

export function useLearningProfile() {
  return useQuery({ queryKey: PROFILE_KEY, queryFn: learningApi.profile });
}

export function useSetCategoryWeight() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, weight }: { id: string; weight: number }) =>
      learningApi.setCategoryWeight(id, weight),
    onSuccess: () => qc.invalidateQueries({ queryKey: PROFILE_KEY }),
  });
}

export function useDeleteKeyword() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (keyword: string) => learningApi.deleteKeyword(keyword),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: PROFILE_KEY });
      // The momentum panels render each keyword's learned_weight and gate
      // their forget button on it, so they go stale the moment a weight is
      // deleted from anywhere -- including the Learning settings panel.
      qc.invalidateQueries({ queryKey: ["stats", "keyword-momentum"] });
    },
  });
}
